import json
import pyotp
from fastapi.testclient import TestClient
from app import main, accounts
from test_workflows import client, login

NEW='NewPrivatePassword2026!'
OLD='BhoomiDemo2026!'


def test_change_password_revokes_sessions_and_reset_links(client):
    login(client)
    with main.db(True) as c:token,_=accounts.new_token(main,c,1,'reset')
    assert client.post('/api/auth/change-password',json={'password':'wrong','new_password':NEW}).status_code==400
    assert client.post('/api/auth/change-password',json={'password':OLD,'new_password':NEW}).status_code==200
    assert client.get('/api/me').status_code==401
    assert client.post('/api/auth/reset-password',json={'token':token,'new_password':OLD}).status_code==400
    assert client.post('/api/auth/login',json={'email':'admin@bhoomi.demo','password':OLD}).status_code==401
    assert client.post('/api/auth/login',json={'email':'admin@bhoomi.demo','password':NEW}).status_code==200


def test_manual_reset_expiry_consumption_permissions(client):
    login(client)
    assert client.post('/api/users/2/recovery-link',json={'password':OLD}).status_code==404
    assert client.post('/api/users/3/recovery-link',json={'password':'wrong'}).status_code==400
    r=client.post('/api/users/3/recovery-link',json={'password':OLD});assert r.status_code==200
    token=r.json()['link'].split('#reset=')[1]
    with main.db() as c:assert c.execute('SELECT token FROM account_tokens WHERE user_id=3').fetchone()[0]!=token
    assert client.post('/api/auth/reset-password',json={'token':token,'new_password':NEW}).status_code==200
    assert client.post('/api/auth/reset-password',json={'token':token,'new_password':NEW}).status_code==400
    login(client)
    token=client.post('/api/users/4/recovery-link',json={'password':OLD}).json()['link'].split('#reset=')[1]
    with main.db(True) as c:c.execute("UPDATE account_tokens SET expires_at='2000-01-01'")
    assert client.post('/api/auth/reset-password',json={'token':token,'new_password':NEW}).status_code==400
    login(client,'rahul')
    assert client.post('/api/users/3/recovery-link',json={'password':OLD}).status_code==403


def mail_config(monkeypatch):
    for key,value in {'SMTP_HOST':'smtp.gmail.com','SMTP_FROM':'sender@example.com','APP_ORIGIN':'https://example.com'}.items():monkeypatch.setenv(key,value)


def test_email_recovery_generic_and_failure_cleanup(client,monkeypatch):
    mail_config(monkeypatch);sent=[]
    monkeypatch.setattr(accounts,'send_email',lambda *args:sent.append(args))
    a=client.post('/api/auth/forgot-password',json={'email':'admin@bhoomi.demo'})
    b=client.post('/api/auth/forgot-password',json={'email':'unknown@example.com'})
    assert a.status_code==b.status_code==200 and a.json()==b.json() and len(sent)==1
    token=sent[0][1].split('#reset=')[1]
    assert client.post('/api/auth/reset-password',json={'token':token,'new_password':NEW}).status_code==200
    def fail(*args):raise RuntimeError('smtp failure')
    monkeypatch.setattr(accounts,'send_email',fail)
    assert client.post('/api/auth/forgot-password',json={'email':'admin@bhoomi.demo'}).status_code==200
    with main.db() as c:assert c.execute('SELECT count(*) FROM account_tokens').fetchone()[0]==0


def test_invitation_activation_and_failed_delivery_rollback(client,monkeypatch):
    mail_config(monkeypatch);sent=[];login(client)
    monkeypatch.setattr(accounts,'send_email',lambda *args:sent.append(args))
    data={'name':'Invited User','email':'invite@example.com','roles':['sales person']}
    r=client.post('/api/invitations',json=data);assert r.status_code==201,r.text
    uid=r.json()['id']
    with main.db() as c:assert c.execute('SELECT invited FROM users WHERE id=?',(uid,)).fetchone()[0]==1
    token=sent[0][1].split('#reset=')[1]
    assert client.post('/api/auth/reset-password',json={'token':token,'new_password':NEW}).status_code==200
    assert client.post('/api/auth/login',json={'email':data['email'],'password':NEW}).status_code==200
    login(client)
    def fail(*args):raise RuntimeError('smtp failure')
    monkeypatch.setattr(accounts,'send_email',fail)
    assert client.post('/api/invitations',json=data|{'email':'failure@example.com'}).status_code==503
    with main.db() as c:assert not c.execute("SELECT 1 FROM users WHERE email='failure@example.com'").fetchone()


def test_mfa_setup_login_replay_recovery_reset_and_disable(client):
    login(client)
    r=client.post('/api/auth/mfa/setup',json={'password':OLD});assert r.status_code==200
    secret=r.json()['secret'];code=pyotp.TOTP(secret).now()
    r=client.post('/api/auth/mfa/confirm',json={'code':code});assert r.status_code==200,r.text
    codes=r.json()['recovery_codes'];assert len(codes)==10
    assert client.get('/api/me').status_code==401
    credentials={'email':'admin@bhoomi.demo','password':OLD}
    assert client.post('/api/auth/login',json=credentials).status_code==401
    assert client.post('/api/auth/login',json=credentials|{'code':code}).status_code==401
    assert client.post('/api/auth/login',json=credentials|{'code':codes[0]}).status_code==200
    assert client.get('/api/auth/security').json()['recovery_codes_remaining']==9
    assert client.post('/api/auth/login',json=credentials|{'code':codes[0]}).status_code==401
    with main.db(True) as c:token,_=accounts.new_token(main,c,1,'reset')
    assert client.post('/api/auth/reset-password',json={'token':token,'new_password':NEW}).status_code==400
    assert client.post('/api/auth/reset-password',json={'token':token,'new_password':NEW,'code':codes[1]}).status_code==200
    credentials['password']=NEW
    assert client.post('/api/auth/login',json=credentials|{'code':codes[2]}).status_code==200
    assert client.post('/api/auth/mfa/disable',json={'password':NEW}).status_code==400
    assert client.post('/api/auth/mfa/disable',json={'password':NEW,'code':codes[3]}).status_code==200
    assert client.post('/api/auth/login',json=credentials).status_code==200


def test_custom_role_rename_sessions_assigned_delete_and_builtin_protection(client):
    login(client)
    data={'name':'listing assistant','permissions':['properties.read']}
    assert client.post('/api/roles',json=data).status_code==201
    assert client.patch('/api/users/3',json={'roles':['listing assistant']}).status_code==200
    other=TestClient(main.app);login(other,'priya')
    updated={'name':'listing reviewer','permissions':['properties.read','quotes.read_all']}
    assert client.put('/api/roles/listing assistant',json=updated).status_code==200
    assert other.get('/api/me').status_code==401
    assert client.delete('/api/roles/listing reviewer').status_code==409
    assert client.patch('/api/users/3',json={'roles':['sales person']}).status_code==200
    assert client.delete('/api/roles/listing reviewer').status_code==200
    assert client.delete('/api/roles/admin').status_code==409
    assert client.put('/api/roles/admin',json=data).status_code==409
    assert client.post('/api/roles',json=data).status_code==201
    assert client.put('/api/roles/listing assistant',json=data|{'permissions':['distributions.release']}).status_code==403
    login(client,'master')
    assert client.patch('/api/users/1',json={'roles':['admin','listing assistant']}).status_code==200
    login(client)
    assert client.put('/api/roles/listing assistant',json=data).status_code==409


def test_disabled_account_and_rate_limits(client):
    login(client)
    r=client.post('/api/users/3/recovery-link',json={'password':OLD});token=r.json()['link'].split('#reset=')[1]
    assert client.patch('/api/users/3',json={'roles':['sales person'],'active':False}).status_code==200
    assert client.post('/api/auth/reset-password',json={'token':token,'new_password':NEW}).status_code==400
    for _ in range(5):assert client.post('/api/auth/change-password',json={'password':'wrong','new_password':NEW}).status_code==400
    assert client.post('/api/auth/change-password',json={'password':'wrong','new_password':NEW}).status_code==429


def test_gmail_transport_uses_tls_and_authenticated_sender(monkeypatch):
    mail_config(monkeypatch)
    monkeypatch.setenv('SMTP_USERNAME','sender@example.com');monkeypatch.setenv('SMTP_PASSWORD','test-app-password')
    monkeypatch.setenv('SMTP_SSL','false');monkeypatch.setenv('SMTP_PORT','587')
    events=[]
    class SMTP:
        def __init__(self,host,port,**kw):assert host=='smtp.gmail.com' and port==587
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def starttls(self,context):events.append('tls')
        def login(self,name,password):assert name=='sender@example.com';events.append('login')
        def send_message(self,message):
            assert message['To']=='recipient@example.com'
            assert 'https://example.com/#reset=test' in message.get_content()
            events.append('send')
    monkeypatch.setattr(accounts.smtplib,'SMTP',SMTP)
    accounts.send_email('recipient@example.com','https://example.com/#reset=test','reset')
    assert events==['tls','login','send']


def test_role_cannot_modify_more_privileged_member(client):
    login(client,'master')
    data={'name':'owner helper','permissions':['properties.read']}
    assert client.post('/api/roles',json=data).status_code==201
    with main.db(True) as c:c.execute("INSERT INTO user_roles VALUES(2,'owner helper')")
    login(client)
    assert client.put('/api/roles/owner helper',json=data).status_code==403


def test_expired_mfa_setup_and_unconfigured_mail(client,monkeypatch):
    monkeypatch.delenv('SMTP_HOST',raising=False)
    assert client.post('/api/auth/forgot-password',json={'email':'admin@bhoomi.demo'}).status_code==503
    login(client)
    r=client.post('/api/auth/mfa/setup',json={'password':OLD});secret=r.json()['secret']
    with main.db(True) as c:c.execute("UPDATE account_security SET pending_expires='2000-01-01'")
    assert client.post('/api/auth/mfa/confirm',json={'code':pyotp.TOTP(secret).now()}).status_code==400
    assert not client.get('/api/auth/security').json()['mfa_enabled']
