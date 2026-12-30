"""Account recovery, invitations and authenticator security for the local database."""
import hashlib
import json
import logging
import os
import secrets
import smtplib
import ssl
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

import pyotp
from fastapi import BackgroundTasks, Depends, HTTPException, Response, Request
from pydantic import BaseModel, Field


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def expires(minutes):
    return (datetime.now(timezone.utc)+timedelta(minutes=minutes)).isoformat()


def init(c):
    c.execute('CREATE TABLE IF NOT EXISTS account_tokens(token TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),kind TEXT NOT NULL,expires_at TEXT NOT NULL)')
    c.execute("CREATE TABLE IF NOT EXISTS account_security(user_id INTEGER PRIMARY KEY REFERENCES users(id),secret TEXT,pending TEXT,pending_expires TEXT,last_step INTEGER DEFAULT -1,recovery TEXT DEFAULT '[]')")
    columns={r['name'] for r in c.execute('PRAGMA table_info(users)')}
    if 'invited' not in columns:
        c.execute('ALTER TABLE users ADD COLUMN invited INTEGER NOT NULL DEFAULT 0')


def mail_ready():
    return bool(os.getenv('SMTP_HOST') and os.getenv('SMTP_FROM') and os.getenv('APP_ORIGIN'))


def send_email(to,link,kind):
    msg=EmailMessage()
    msg['From']=os.environ['SMTP_FROM'];msg['To']=to
    msg['Subject']='Your Bhoomi invitation' if kind=='invite' else 'Reset your Bhoomi password'
    msg.set_content(f'Use this one-time link to set your Bhoomi password:\n\n{link}\n\nThis link expires in {"24 hours" if kind=="invite" else "30 minutes"}. If you did not request this, ignore this email.')
    implicit=os.getenv('SMTP_SSL','false').lower()=='true'
    cls=smtplib.SMTP_SSL if implicit else smtplib.SMTP
    options={'context':ssl.create_default_context()} if implicit else {}
    with cls(os.environ['SMTP_HOST'],int(os.getenv('SMTP_PORT') or ('465' if implicit else '587')),timeout=15,**options) as smtp:
        if not implicit: smtp.starttls(context=ssl.create_default_context())
        if os.getenv('SMTP_USERNAME'): smtp.login(os.environ['SMTP_USERNAME'],os.environ['SMTP_PASSWORD'])
        smtp.send_message(msg)


def limit(m,key,maximum=6):
    # Own transaction: failed authentication must not roll back attempt counts.
    with m.db(True) as c:
        a=c.execute('SELECT count FROM login_attempts WHERE key=? AND expires_at>?',(key,m.now())).fetchone()
        if a and a['count']>=maximum: raise HTTPException(429,'Too many attempts. Try again in 15 minutes.')
        c.execute('INSERT OR REPLACE INTO login_attempts VALUES(?,?,?)',(key,a['count']+1 if a else 1,expires(15)))


def factor(c,uid,code):
    row=c.execute('SELECT * FROM account_security WHERE user_id=?',(uid,)).fetchone()
    if not row or not row['secret']: return True
    otp=pyotp.TOTP(row['secret']);step=int(time.time()//30)
    for candidate in (step-1,step,step+1):
        if candidate>row['last_step'] and secrets.compare_digest(otp.at(candidate*30),code.strip()):
            c.execute('UPDATE account_security SET last_step=? WHERE user_id=?',(candidate,uid));return True
    codes=json.loads(row['recovery'])
    hashed=digest(code.strip())
    if hashed in codes:
        codes.remove(hashed);c.execute('UPDATE account_security SET recovery=? WHERE user_id=?',(json.dumps(codes),uid));return True
    return False


def invalidate(c,uid):
    c.execute('DELETE FROM sessions WHERE user_id=?',(uid,))
    c.execute('DELETE FROM account_tokens WHERE user_id=?',(uid,))
    c.execute('UPDATE account_security SET pending=NULL,pending_expires=NULL WHERE user_id=?',(uid,))


def new_token(m,c,uid,kind):
    token=secrets.token_urlsafe(32)
    c.execute('DELETE FROM account_tokens WHERE user_id=?',(uid,))
    c.execute('INSERT INTO account_tokens VALUES(?,?,?,?)',(digest(token),uid,kind,expires(1440 if kind=='invite' else 30)))
    origin=os.getenv('APP_ORIGIN','http://127.0.0.1:8000').rstrip('/')
    return token,origin+'/#reset='+token


class EmailIn(BaseModel):
    email:str=Field(max_length=200,pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')


class Proof(BaseModel):
    password:str=Field(max_length=200)
    code:str=Field(default='',max_length=100)


class Change(Proof):
    new_password:str=Field(min_length=12,max_length=200)


class Reset(BaseModel):
    token:str=Field(min_length=20,max_length=200)
    new_password:str=Field(min_length=12,max_length=200)
    code:str=Field(default='',max_length=100)


class Confirm(BaseModel):
    code:str=Field(min_length=6,max_length=100)


class Invite(BaseModel):
    name:str=Field(min_length=2,max_length=120)
    email:str=Field(max_length=200,pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
    roles:list[str]=Field(min_length=1,max_length=20)


def register(m):
    app=m.app
    def password_policy(password):
        if m.APP_ENV!='local' and password=='BhoomiDemo2026!':
            raise HTTPException(422,'Choose a private password instead of the shared demo password')

    def prove(c,user,data):
        row=c.execute('SELECT password FROM users WHERE id=?',(user['id'],)).fetchone()
        if not m.check_password(data.password,row['password']) or not factor(c,user['id'],data.code):
            raise HTTPException(400,'Password or authenticator/recovery code is incorrect')

    def deliver_reset(email):
        with m.db(True) as c:
            user=c.execute('SELECT * FROM users WHERE email=? AND active=1 AND invited=0',(email,)).fetchone()
            if not user:return
            token,link=new_token(m,c,user['id'],'reset')
        try:send_email(email,link,'reset')
        except Exception:
            with m.db(True) as c:c.execute('DELETE FROM account_tokens WHERE token=?',(digest(token),))
            logging.getLogger(__name__).error('Bhoomi recovery email delivery failed; check SMTP configuration')

    @app.post('/api/auth/forgot-password')
    def forgot(data:EmailIn,background:BackgroundTasks,request:Request):
        limit(m,"forgot-ip:"+(request.client.host if request.client else "unknown"),20)
        if not mail_ready():raise HTTPException(503,'Email recovery is not configured. Ask your administrator for a recovery link.')
        limit(m,'forgot:'+digest(data.email.strip().lower()),3)
        background.add_task(deliver_reset,data.email.strip().lower())
        return {'ok':True,'message':'If an eligible account exists, a recovery email will be sent.'}

    @app.post('/api/auth/reset-password')
    def reset(data:Reset,response:Response,request:Request):
        limit(m,"reset-ip:"+(request.client.host if request.client else "unknown"),20)
        password_policy(data.new_password);limit(m,'reset:'+digest(data.token))
        with m.db(True) as c:
            row=c.execute('SELECT t.*,u.active,u.invited FROM account_tokens t JOIN users u ON u.id=t.user_id WHERE token=? AND expires_at>?',(digest(data.token),m.now())).fetchone()
            if not row or not row['active']:raise HTTPException(400,'This link is invalid or expired. Request a new link.')
            if not factor(c,row['user_id'],data.code):raise HTTPException(400,'Enter a valid authenticator or recovery code')
            c.execute('UPDATE users SET password=?,invited=0 WHERE id=?',(m.password_hash(data.new_password),row['user_id']))
            invalidate(c,row['user_id'])
            m.audit(c,{'id':row['user_id']},'password set through recovery','user',row['user_id'])
        response.delete_cookie('bhoomi_session');return {'ok':True}

    @app.post('/api/auth/change-password')
    def change(data:Change,response:Response,user=Depends(m.current_user)):
        password_policy(data.new_password);limit(m,'security:'+str(user['id']))
        with m.db(True) as c:
            prove(c,user,data)
            c.execute('UPDATE users SET password=? WHERE id=?',(m.password_hash(data.new_password),user['id']))
            invalidate(c,user['id']);m.audit(c,user,'password changed','user',user['id'])
        response.delete_cookie('bhoomi_session');return {'ok':True}

    @app.get('/api/auth/security')
    def status(user=Depends(m.current_user)):
        with m.db() as c:r=c.execute('SELECT secret,recovery FROM account_security WHERE user_id=?',(user['id'],)).fetchone()
        return {'mfa_enabled':bool(r and r['secret']),'recovery_codes_remaining':len(json.loads(r['recovery'])) if r else 0,'email_available':mail_ready()}

    @app.post('/api/auth/mfa/setup')
    def setup(data:Proof,user=Depends(m.current_user)):
        limit(m,'security:'+str(user['id']))
        with m.db(True) as c:
            prove(c,user,data)
            r=c.execute('SELECT secret FROM account_security WHERE user_id=?',(user['id'],)).fetchone()
            if r and r['secret']:raise HTTPException(409,'Authenticator is already enabled')
            secret=pyotp.random_base32()
            c.execute('INSERT INTO account_security(user_id,pending,pending_expires) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET pending=excluded.pending,pending_expires=excluded.pending_expires',(user['id'],secret,expires(10)))
        return {'secret':secret,'uri':pyotp.TOTP(secret).provisioning_uri(name=user['email'],issuer_name='Bhoomi')}

    @app.post('/api/auth/mfa/confirm')
    def confirm(data:Confirm,response:Response,user=Depends(m.current_user)):
        limit(m,'security:'+str(user['id']))
        with m.db(True) as c:
            row=c.execute('SELECT * FROM account_security WHERE user_id=?',(user['id'],)).fetchone()
            if not row or not row['pending'] or row['pending_expires']<m.now() or not pyotp.TOTP(row['pending']).verify(data.code):
                raise HTTPException(400,'Setup expired or code is incorrect. Try again.')
            codes=[secrets.token_hex(8) for _ in range(10)]
            c.execute('UPDATE account_security SET secret=pending,pending=NULL,pending_expires=NULL,last_step=?,recovery=? WHERE user_id=?',(int(time.time()//30),json.dumps([digest(x) for x in codes]),user['id']))
            invalidate(c,user['id']);m.audit(c,user,'authenticator enabled','user',user['id'])
        response.delete_cookie('bhoomi_session');return {'recovery_codes':codes}

    @app.post('/api/auth/mfa/disable')
    def disable(data:Proof,response:Response,user=Depends(m.current_user)):
        limit(m,'security:'+str(user['id']))
        with m.db(True) as c:
            prove(c,user,data)
            c.execute('DELETE FROM account_security WHERE user_id=?',(user['id'],))
            invalidate(c,user['id']);m.audit(c,user,'authenticator disabled','user',user['id'])
        response.delete_cookie('bhoomi_session');return {'ok':True}

    @app.post('/api/users/{uid}/recovery-link')
    def recovery_link(uid:int,data:Proof,user=Depends(m.require('users.manage'))):
        limit(m,'security:'+str(user['id']))
        with m.db(True) as c:
            prove(c,user,data)
            target=c.execute('SELECT * FROM users WHERE id=? AND active=1',(uid,)).fetchone()
            roles=[r[0] for r in c.execute('SELECT role FROM user_roles WHERE user_id=?',(uid,))]
            if not target or ('master' in roles and not m.is_master(user)):raise HTTPException(404,'User not found')
            m.validate_roles(c,roles,user)
            _,link=new_token(m,c,uid,'invite' if target['invited'] else 'reset')
            m.audit(c,user,'recovery link issued','user',uid)
        return {'link':link}

    @app.post('/api/invitations',status_code=201)
    def invite(data:Invite,user=Depends(m.require('users.manage'))):
        if not mail_ready():raise HTTPException(503,'Configure SMTP before sending invitations. You can create an account and issue a recovery link instead.')
        limit(m,'invite:'+str(user['id']),10)
        with m.db(True) as c:
            m.validate_roles(c,data.roles,user)
            if c.execute('SELECT 1 FROM users WHERE email=?',(data.email.lower(),)).fetchone():raise HTTPException(409,'Email already exists. Use the existing account’s recovery link.')
            uid=c.execute('INSERT INTO users(name,email,password,invited) VALUES(?,?,?,1)',(data.name,data.email.lower(),m.password_hash(secrets.token_urlsafe(48)))).lastrowid
            c.executemany('INSERT INTO user_roles VALUES(?,?)',[(uid,r) for r in set(data.roles)])
            _,link=new_token(m,c,uid,'invite')
            try:send_email(data.email.lower(),link,'invite')
            except Exception:raise HTTPException(503,'Invitation email could not be sent. Check SMTP settings and try again.') from None
            m.audit(c,user,'invitation emailed','user',uid)
        return {'id':uid}
