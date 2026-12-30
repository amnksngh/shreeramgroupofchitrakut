from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager, asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Depends, HTTPException, Request, Response, Form, File, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from .images import read_photo
from . import accounts

ROOT = Path(__file__).parent
DB_PATH = os.getenv('DATABASE_PATH', str(ROOT.parent / 'data' / 'bhoomi.db'))
APP_ENV = os.getenv('APP_ENV', 'local')
DEMO = os.getenv('DEMO_MODE', 'false').lower() == 'true'
SECURE = os.getenv('COOKIE_SECURE', 'false').lower() == 'true'
PERMISSIONS = {
    'properties.read', 'properties.own', 'properties.create', 'properties.manage',
    'quotes.create', 'quotes.read_all', 'quotes.approve', 'visits.create', 'visits.read_all',
    'analytics.read', 'users.manage', 'roles.manage', 'sales.settle',
    'distributions.read', 'distributions.evaluate', 'distributions.reserve', 'distributions.release',
}
ROLES = {
    'master': sorted(PERMISSIONS),
    'admin': sorted(PERMISSIONS - {'distributions.reserve', 'distributions.release'}),
    'general manager': ['properties.read', 'properties.create', 'properties.manage', 'quotes.create', 'quotes.read_all', 'quotes.approve', 'visits.create', 'visits.read_all', 'analytics.read', 'distributions.read', 'distributions.evaluate'],
    'sales manager': ['properties.read', 'properties.create', 'properties.manage', 'quotes.create', 'quotes.read_all', 'quotes.approve', 'visits.create', 'visits.read_all', 'analytics.read'],
    'accounts manager': ['properties.read', 'sales.settle', 'distributions.read', 'distributions.evaluate', 'analytics.read', 'quotes.read_all'],
    'blogger': ['properties.read'],
    'human resource manager': ['users.manage'],
    'receptionist': ['properties.read', 'visits.create', 'visits.read_all'],
    'sales person': ['properties.read', 'properties.create', 'quotes.create', 'visits.create'],
    'property owner': ['properties.own'],
}


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def db(write=False):
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    try:
        if write:
            conn.execute('BEGIN IMMEDIATE')
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()
    return f'{salt}:{digest}'


def check_password(password, encoded):
    return hmac.compare_digest(password_hash(password, encoded.split(':')[0]), encoded)


def audit(c, user, action, kind, item_id):
    c.execute('INSERT INTO audit(actor_id,action,kind,item_id,created_at) VALUES(?,?,?,?,?)',
              (user['id'], action, kind, item_id, now()))


def validate_deployment():
    if APP_ENV not in {'local', 'sandbox', 'production'}:
        raise RuntimeError('APP_ENV must be local, sandbox, or production')
    if APP_ENV != 'local':
        if DEMO:
            raise RuntimeError('Public deployments cannot enable shared demo credentials')
        if not SECURE or not os.getenv('APP_ORIGIN', '').startswith('https://'):
            raise RuntimeError('Public deployments require secure cookies and an HTTPS APP_ORIGIN')
        if os.getenv('BOOTSTRAP_PASSWORD') == 'BhoomiDemo2026!':
            raise RuntimeError('Use a unique deployment password, not the shared demo password')


def init_db():
    validate_deployment()
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    with db(True) as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS roles(name TEXT PRIMARY KEY, permissions TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL, active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS user_roles(user_id INTEGER REFERENCES users(id), role TEXT REFERENCES roles(name), PRIMARY KEY(user_id,role));
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), expires_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS login_attempts(key TEXT PRIMARY KEY, count INTEGER NOT NULL, expires_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS properties(id INTEGER PRIMARY KEY, title TEXT NOT NULL, area TEXT NOT NULL, address TEXT NOT NULL, type TEXT NOT NULL, size INTEGER NOT NULL CHECK(size>0), asking INTEGER NOT NULL CHECK(asking>0), minimum INTEGER NOT NULL CHECK(minimum>0), description TEXT NOT NULL, status TEXT DEFAULT 'available', listed_by INTEGER REFERENCES users(id), owner_id INTEGER REFERENCES users(id), image INTEGER DEFAULT 0, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS quotes(id INTEGER PRIMARY KEY, property_id INTEGER REFERENCES properties(id), user_id INTEGER REFERENCES users(id), buyer TEXT NOT NULL, phone TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0), status TEXT NOT NULL, notes TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS visits(id INTEGER PRIMARY KEY, property_id INTEGER REFERENCES properties(id), user_id INTEGER REFERENCES users(id), buyer TEXT NOT NULL, phone TEXT NOT NULL, scheduled_at TEXT NOT NULL, status TEXT DEFAULT 'scheduled', notes TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sales(id INTEGER PRIMARY KEY, property_id INTEGER UNIQUE REFERENCES properties(id), quote_id INTEGER UNIQUE REFERENCES quotes(id), amount INTEGER NOT NULL, reserve INTEGER, status TEXT DEFAULT 'awaiting_reserve', reference TEXT NOT NULL, settled_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS contributions(id INTEGER PRIMARY KEY, sale_id INTEGER REFERENCES sales(id), user_id INTEGER REFERENCES users(id), points INTEGER NOT NULL CHECK(points>0), reason TEXT NOT NULL, UNIQUE(sale_id,user_id));
        CREATE TABLE IF NOT EXISTS allocations(id INTEGER PRIMARY KEY, sale_id INTEGER REFERENCES sales(id), user_id INTEGER REFERENCES users(id), amount INTEGER NOT NULL, created_at TEXT NOT NULL, UNIQUE(sale_id,user_id));
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, actor_id INTEGER REFERENCES users(id), action TEXT NOT NULL, kind TEXT NOT NULL, item_id INTEGER NOT NULL, created_at TEXT NOT NULL);
        ''')
        # Additive, idempotent upgrade for databases created before listing details v2.
        columns = {r['name'] for r in c.execute('PRAGMA table_info(properties)')}
        for name, kind in [('latitude', 'REAL'), ('longitude', 'REAL'), ('owner_name', 'TEXT'), ('owner_phone', "TEXT DEFAULT ''")]:
            if name not in columns:
                c.execute(f'ALTER TABLE properties ADD COLUMN {name} {kind}')
        c.execute('CREATE TABLE IF NOT EXISTS property_images(property_id INTEGER PRIMARY KEY REFERENCES properties(id) ON DELETE CASCADE, data BLOB NOT NULL)')
        # Preserve legacy photos while allowing an ordered gallery per listing.
        if 'id' not in {r['name'] for r in c.execute('PRAGMA table_info(property_images)')}:
            c.execute('ALTER TABLE property_images RENAME TO property_images_legacy')
            c.execute('CREATE TABLE property_images(id INTEGER PRIMARY KEY AUTOINCREMENT, property_id INTEGER NOT NULL REFERENCES properties(id) ON DELETE CASCADE, data BLOB NOT NULL)')
            c.execute('INSERT INTO property_images(property_id,data) SELECT property_id,data FROM property_images_legacy')
            c.execute('DROP TABLE property_images_legacy')
        c.execute('CREATE INDEX IF NOT EXISTS property_images_listing ON property_images(property_id,id)')
        accounts.init(c)
        if APP_ENV != 'local':
            for row in c.execute('SELECT password FROM users'):
                if check_password('BhoomiDemo2026!', row['password']):
                    raise RuntimeError('This database contains shared demo credentials. Use a new deployment database.')
        for role, permissions in ROLES.items():
            c.execute('INSERT OR IGNORE INTO roles VALUES(?,?)', (role, json.dumps(permissions)))
        if c.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0:
            if DEMO:
                seed(c)
            else:
                password = os.getenv('BOOTSTRAP_PASSWORD', '')
                if len(password) < 12:
                    raise RuntimeError('Set BOOTSTRAP_PASSWORD (12+ characters), or explicitly set DEMO_MODE=true for sample data.')
                c.execute('INSERT INTO users(name,email,password) VALUES(?,?,?)', ('Owner', os.getenv('BOOTSTRAP_EMAIL', 'owner@bhoomi.local'), password_hash(password)))
                c.execute('INSERT INTO user_roles VALUES(1,?)', ('master',))


def seed(c):
    people = [('Arjun Verma', 'admin', ['admin']), ('Private Owner', 'master', ['master']), ('Priya Sharma', 'priya', ['sales person']), ('Rahul Singh', 'rahul', ['sales person']), ('Neha Gupta', 'accounts', ['accounts manager']), ('Suresh Mishra', 'owner', ['property owner'])]
    for name, email, roles in people:
        uid = c.execute('INSERT INTO users(name,email,password) VALUES(?,?,?)', (name, email+'@bhoomi.demo', password_hash('BhoomiDemo2026!'))).lastrowid
        c.executemany('INSERT INTO user_roles VALUES(?,?)', [(uid,r) for r in roles])
    rows = [
        ('The Courtyard Residence','Karwi','Civil Lines, near Karwi railway station','Villa',2400,8500000,7800000,'A thoughtfully planned family home with a private courtyard, generous natural light and excellent access to the city.',0),
        ('Mandakini Greens','Sitapur','Parikrama Marg, Sitapur','Plot',3200,4200000,3800000,'An open residential plot in a growing neighbourhood, with road access and space for your next chapter.',1),
        ('A home at Shanti Vihar','Karwi','Shanti Vihar, Karwi','House',1800,5800000,5300000,'A welcoming independent home with a terrace, three bedrooms and a quiet residential setting.',2),
        ('The High Street Address','Rajapur','Main market road, Rajapur','Commercial',1250,7200000,6600000,'A street-facing commercial space with strong visibility in an established local market.',3),
        ('Riverbend Estate','Mau','Mau–Chitrakoot Road','Land',12000,9600000,8800000,'An expansive parcel with road frontage. Land use and title verification required before purchase.',4),
        ('Parkside Family Home','Manikpur','Station Road, Manikpur','House',2100,6400000,5900000,'A comfortable family residence with a landscaped front garden and easy access to everyday essentials.',5),
        ('Civil Lines Retreat','Karwi','Civil Lines, Karwi','Villa',2800,11200000,10200000,'Spacious interiors and a private garden in a well-connected residential pocket.',0),
        ('Sitapur Corner Plot','Sitapur','Hanuman Dhara Road, Sitapur','Plot',2000,3500000,3100000,'A corner residential plot with two-sided access and a convenient neighbourhood location.',1),
    ]
    for i, row in enumerate(rows):
        title, area, address, typ, size, asking, minimum, desc, img = row
        c.execute('INSERT INTO properties(title,area,address,type,size,asking,minimum,description,listed_by,owner_id,image,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', (title,area,address,typ,size,asking,minimum,desc,3+i%2,6,img,(datetime.now(timezone.utc)-timedelta(days=12+i*4)).isoformat()))
    for pid,uid,buyer,amount,status,days in [(1,3,'Amit Tiwari',8200000,'approved',1),(1,4,'Rohit Agarwal',7700000,'pending',2),(2,3,'Meera Sinha',4000000,'approved',2),(3,4,'Vikas Dubey',5100000,'pending',3),(7,3,'Anil Pandey',10800000,'won',42),(8,4,'Kavita Jain',3300000,'won',15)]:
        c.execute('INSERT INTO quotes(property_id,user_id,buyer,phone,amount,status,notes,created_at) VALUES(?,?,?,?,?,?,?,?)',(pid,uid,buyer,'9876543210',amount,status,'Sample buyer enquiry',(datetime.now(timezone.utc)-timedelta(days=days)).isoformat()))
    for pid,uid,buyer,hours in [(1,3,'Amit Tiwari',3),(2,3,'Meera Sinha',26),(3,4,'Vikas Dubey',5)]:
        c.execute('INSERT INTO visits(property_id,user_id,buyer,phone,scheduled_at,notes,created_at) VALUES(?,?,?,?,?,?,?)',(pid,uid,buyer,'9876543210',(datetime.now(timezone.utc)+timedelta(hours=hours)).isoformat(),'Meet at the property entrance',now()))
    for pid,qid,amount,days in [(7,5,10800000,42),(8,6,3300000,15)]:
        c.execute("UPDATE properties SET status='sold' WHERE id=?",(pid,))
        sid = c.execute('INSERT INTO sales(property_id,quote_id,amount,reference,settled_at) VALUES(?,?,?,?,?)',(pid,qid,amount,f'DEMO-SETTLEMENT-{pid}',(datetime.now(timezone.utc)-timedelta(days=days)).isoformat())).lastrowid
        c.execute('INSERT INTO contributions(sale_id,user_id,points,reason) VALUES(?,?,?,?)',(sid,3 if pid==7 else 4,70,'Buyer sourcing and negotiation'))
        c.execute('INSERT INTO contributions(sale_id,user_id,points,reason) VALUES(?,?,?,?)',(sid,1,30,'Listing and closing support'))


@asynccontextmanager
async def lifespan(app):
    init_db()
    yield


app = FastAPI(title='Bhoomi Sales Operations', version='1.0.0', lifespan=lifespan, docs_url='/docs' if APP_ENV == 'local' else None, redoc_url='/redoc' if APP_ENV == 'local' else None, openapi_url='/openapi.json' if APP_ENV == 'local' else None)


@app.middleware('http')
async def security(request: Request, call_next):
    # Uvicorn trusts forwarded scheme only from its loopback tunnel/proxy peer.
    # Keep the process health probe available locally over HTTP.
    if APP_ENV != 'local' and request.url.scheme != 'https' and request.url.path != '/health':
        destination = os.environ['APP_ORIGIN'].rstrip('/') + request.url.path
        if request.url.query:
            destination += '?' + request.url.query
        return RedirectResponse(destination,status_code=307)
    if request.method not in ('GET','HEAD','OPTIONS'):
        origin = request.headers.get('origin')
        expected = os.getenv('APP_ORIGIN', str(request.base_url).rstrip('/'))
        if (origin and origin != expected) or request.headers.get('sec-fetch-site') == 'cross-site':
            return Response('Cross-origin requests are not allowed', status_code=403)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Referrer-Policy'] = 'same-origin'
    response.headers['Content-Security-Policy'] = "default-src 'self'; img-src 'self' blob: https://images.unsplash.com; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    if APP_ENV != 'local':
        response.headers['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
    if APP_ENV == 'sandbox':
        response.headers['Cache-Control'] = 'no-store'
    if request.url.path.startswith('/api'):
        response.headers['Cache-Control'] = 'no-store'
    return response


def profile(c, uid):
    user = c.execute('SELECT id,name,email,active FROM users WHERE id=?',(uid,)).fetchone()
    if not user or not user['active']:
        raise HTTPException(401, 'Please sign in again')
    roles = [r[0] for r in c.execute('SELECT role FROM user_roles WHERE user_id=?',(uid,))]
    permissions = set()
    for r in roles:
        permissions.update(json.loads(c.execute('SELECT permissions FROM roles WHERE name=?',(r,)).fetchone()[0]))
    return dict(user) | {'roles':roles, 'permissions':sorted(permissions)}


def current_user(request: Request):
    token = request.cookies.get('bhoomi_session','')
    with db() as c:
        s = c.execute('SELECT user_id FROM sessions WHERE token=? AND expires_at>?',(hashlib.sha256(token.encode()).hexdigest(),now())).fetchone()
        if not s:
            raise HTTPException(401, 'Please sign in')
        return profile(c,s[0])


def require(permission):
    def dependency(user=Depends(current_user)):
        if permission not in user['permissions']:
            raise HTTPException(403, 'You do not have permission for this action')
        return user
    return dependency


def is_master(user):
    return 'master' in user['roles']


def person_name(c, uid, user):
    hidden = c.execute("SELECT 1 FROM user_roles WHERE user_id=? AND role='master'",(uid,)).fetchone()
    if hidden and not is_master(user):
        return 'Private account'
    r = c.execute('SELECT name FROM users WHERE id=?',(uid,)).fetchone()
    return r[0] if r else 'Unassigned'


def get_property(c,pid):
    row = c.execute('SELECT * FROM properties WHERE id=?',(pid,)).fetchone()
    if not row:
        raise HTTPException(404,'Property not found')
    return dict(row)


def can_read_property(user,p):
    if p['status']=='draft':
        return 'properties.create' in user['permissions'] or ('properties.own' in user['permissions'] and p['owner_id']==user['id'])
    return 'properties.read' in user['permissions'] or ('properties.own' in user['permissions'] and p['owner_id']==user['id'])


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)
    code: str = Field(default='',max_length=100)


@app.get('/api/config')
def config():
    return {'demo':DEMO,'environment':APP_ENV}


@app.post('/api/auth/login')
def login(data:Login, request:Request, response:Response):
    key = hashlib.sha256(((request.client.host if request.client else '') + data.email.lower()).encode()).hexdigest()
    with db(True) as c:
        a = c.execute('SELECT * FROM login_attempts WHERE key=? AND expires_at>?',(key,now())).fetchone()
        if a and a['count'] >= 10:
            raise HTTPException(429,'Too many attempts. Try again in 15 minutes.')
        row = c.execute('SELECT * FROM users WHERE email=? AND active=1 AND invited=0',(data.email.strip().lower(),)).fetchone()
        valid = row and check_password(data.password,row['password']) and accounts.factor(c,row['id'],data.code)
        if not valid:
            c.execute('INSERT INTO login_attempts VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET count=?,expires_at=?',(key,1,(datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat(), a['count']+1 if a else 1,(datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat()))
        else:
            c.execute('DELETE FROM login_attempts WHERE key=?',(key,))
            token = secrets.token_urlsafe(32)
            c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),row['id'],(datetime.now(timezone.utc)+timedelta(hours=12)).isoformat()))
            result = profile(c,row['id'])
    if not valid:
        raise HTTPException(401,'Email, password, or authenticator/recovery code is incorrect')
    response.set_cookie('bhoomi_session',token,httponly=True,secure=SECURE,samesite='strict',max_age=43200)
    return result


@app.post('/api/auth/logout')
def logout(request:Request,response:Response):
    with db(True) as c:
        c.execute('DELETE FROM sessions WHERE token=?',(hashlib.sha256(request.cookies.get('bhoomi_session','').encode()).hexdigest(),))
    response.delete_cookie('bhoomi_session')
    return {'ok':True}


@app.get('/api/me')
def me(user=Depends(current_user)):
    return user


class PropertyIn(BaseModel):
    title: str = Field(default='',max_length=120)
    area: str = Field(min_length=2,max_length=80)
    address: str = Field(min_length=3,max_length=250)
    type: Literal['House','Villa','Plot','Commercial','Land','Apartment']
    size: int = Field(gt=0,le=100000000)
    asking: int = Field(gt=0,le=100000000000)
    minimum: int | None = Field(default=None,gt=0,le=100000000000)
    owner_phone: str = Field(default='',max_length=20,pattern=r'^$|^\+?[0-9 ()-]{7,20}$')
    description: str = Field(max_length=3000,default='')
    owner_id: int | None = Field(default=None,gt=0)
    owner_name: str = Field(default='',max_length=120)
    latitude: float | None = Field(default=None,ge=-90,le=90,allow_inf_nan=False)
    longitude: float | None = Field(default=None,ge=-180,le=180,allow_inf_nan=False)

    @field_validator('title', 'owner_name', mode='before')
    @classmethod
    def trim_names(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode='after')
    def validate_listing(self):
        if self.title and len(self.title) < 3:
            raise ValueError('A custom property name must be at least 3 characters')
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError('Enter both latitude and longitude, or leave both empty')
        return self


@app.get('/api/properties')
def properties(q:str='',area:str='',type:str='',status:str='',sort:str='newest',max_price:int|None=None,user=Depends(current_user)):
    if not ({'properties.read','properties.own','properties.create'} & set(user['permissions'])):
        raise HTTPException(403,'Property access required')
    with db() as c:
        rows = c.execute('SELECT * FROM properties ORDER BY created_at DESC').fetchall()
        result=[]
        for row in rows:
            p=dict(row)
            if not can_read_property(user,p): continue
            if q.lower() not in (p['title']+' '+p['address']+' '+p['area']).lower(): continue
            if area and p['area']!=area: continue
            if type and p['type']!=type: continue
            if status and p['status']!=status: continue
            if max_price is not None and p['asking']>max_price: continue
            p['listed_by_name']=person_name(c,p['listed_by'],user)
            if p['owner_id']:
                p['owner_name'] = person_name(c,p['owner_id'],user)
            p['image_url'] = f"/api/properties/{p['id']}/image" if c.execute('SELECT 1 FROM property_images WHERE property_id=?',(p['id'],)).fetchone() else None
            p['photos'] = [{'id':r['id'],'url':f"/api/properties/{p['id']}/photos/{r['id']}"} for r in c.execute('SELECT id FROM property_images WHERE property_id=? ORDER BY id',(p['id'],))]
            p['quote_count']=c.execute('SELECT COUNT(*) FROM quotes WHERE property_id=?',(p['id'],)).fetchone()[0]
            p['highest_quote']=c.execute("SELECT MAX(amount) FROM quotes WHERE property_id=? AND status IN ('approved','won')",(p['id'],)).fetchone()[0]
            p['can_edit']='properties.manage' in user['permissions'] or (p['listed_by']==user['id'] and 'properties.create' in user['permissions'])
            if not p['can_edit'] and 'quotes.approve' not in user['permissions']:
                p.pop('minimum')
            result.append(p)
        if sort in ('price_asc','price_desc'):
            result.sort(key=lambda p:p['asking'],reverse=sort=='price_desc')
        return result


def save_property(data:PropertyIn, user, image:bytes|None=None, photos=None):
    draft = 'properties.create' not in user['permissions']
    if draft:
        if 'properties.own' not in user['permissions']:
            raise HTTPException(403,'Property submission access required')
        if data.owner_id not in (None,user['id']):
            raise HTTPException(403,'You can only submit your own property')
        if not data.owner_phone.strip():
            raise HTTPException(422,'Enter a contact phone number for the listing team')
        data = data.model_copy(update={'owner_id':user['id'],'owner_name':user['name'],'minimum':data.asking})
    if data.minimum is None:
        raise HTTPException(422,'Set an auto-approval minimum')
    if data.minimum>data.asking:
        raise HTTPException(422,'Minimum cannot exceed asking price')
    with db(True) as c:
        owner = None
        if data.owner_id is not None:
            owner = c.execute("SELECT u.name FROM users u JOIN user_roles r ON r.user_id=u.id WHERE u.id=? AND u.active=1 AND r.role='property owner' AND NOT EXISTS(SELECT 1 FROM user_roles WHERE user_id=u.id AND role='master')",(data.owner_id,)).fetchone()
            if not owner:
                raise HTTPException(422,'Select an active property owner')
        owner_name = owner['name'] if owner else data.owner_name
        title = data.title or owner_name
        if not title:
            raise HTTPException(422,'Enter a property name, select its current owner, or enter the current owner’s name')
        d=data.model_dump() | {'title':title,'owner_name':owner_name,'listed_by':user['id'],'created_at':now(), 'status':'draft' if draft else 'available', 'image': {'Plot':1,'Land':4,'Commercial':3,'House':2,'Apartment':3}.get(data.type,0)}
        pid=c.execute('INSERT INTO properties(title,area,address,type,size,asking,minimum,description,owner_id,owner_name,latitude,longitude,listed_by,created_at,image,status,owner_phone) VALUES(:title,:area,:address,:type,:size,:asking,:minimum,:description,:owner_id,:owner_name,:latitude,:longitude,:listed_by,:created_at,:image,:status,:owner_phone)',d).lastrowid
        for raw in ([image] if image is not None else (photos or [])):
            c.execute('INSERT INTO property_images(property_id,data) VALUES(?,?)',(pid,raw))
        audit(c,user,'submitted draft' if draft else 'created','property',pid)
        return {'id':pid,'title':title,'status':d['status']}


@app.post('/api/properties',status_code=201)
def create_property(data:PropertyIn,user=Depends(current_user)):
    return save_property(data,user)


@app.post('/api/properties/with-image',status_code=201)
def create_property_with_image(payload:str=Form(...,max_length=20000), image:UploadFile=File(...), user=Depends(current_user)):
    # Validate both inputs before writing: an invalid image never leaves a partial listing.
    try:
        data = PropertyIn.model_validate_json(payload)
    except ValidationError as exc:
        image.file.close()
        raise HTTPException(422, '; '.join(e['msg'] for e in exc.errors())) from exc
    return save_property(data,user,read_photo(image))


MAX_PROPERTY_PHOTOS = 10


def read_photos(images):
    try:
        if not 1 <= len(images) <= MAX_PROPERTY_PHOTOS:
            raise HTTPException(422,'Choose between 1 and 10 photos')
        return [read_photo(image) for image in images]
    finally:
        for image in images:
            image.file.close()


@app.post('/api/properties/with-images',status_code=201)
def create_property_with_images(payload:str=Form(...,max_length=20000), images:list[UploadFile]=File(...), user=Depends(current_user)):
    try:
        data = PropertyIn.model_validate_json(payload)
        return save_property(data,user,photos=read_photos(images))
    except ValidationError as exc:
        raise HTTPException(422, '; '.join(e['msg'] for e in exc.errors())) from exc
    finally:
        for image in images:
            image.file.close()


def editable_property(c,pid,user):
    p=get_property(c,pid)
    if not ('properties.manage' in user['permissions'] or (p['listed_by']==user['id'] and 'properties.create' in user['permissions'])):
        raise HTTPException(403,'Only the lister or a property manager can edit this listing')
    if p['status']!='available':
        raise HTTPException(409,'Only available published listings can be edited')
    return p


@app.put('/api/properties/{pid}')
def edit_property(pid:int,data:PropertyIn,user=Depends(current_user)):
    with db(True) as c:
        editable_property(c,pid,user)
        if data.minimum is None or data.minimum > data.asking:
            raise HTTPException(422,'Set a positive minimum no greater than the asking price')
        owner_name=data.owner_name
        if data.owner_id is not None:
            owner=c.execute("SELECT u.name FROM users u JOIN user_roles r ON r.user_id=u.id WHERE u.id=? AND u.active=1 AND r.role='property owner' AND NOT EXISTS(SELECT 1 FROM user_roles WHERE user_id=u.id AND role='master')",(data.owner_id,)).fetchone()
            if not owner:
                raise HTTPException(422,'Select an active property owner')
            owner_name=owner['name']
        title=data.title or owner_name
        if not title:
            raise HTTPException(422,'Enter a property name or current owner')
        d=data.model_dump() | {'title':title,'owner_name':owner_name,'id':pid}
        c.execute('UPDATE properties SET title=:title,area=:area,address=:address,type=:type,size=:size,asking=:asking,minimum=:minimum,description=:description,owner_id=:owner_id,owner_name=:owner_name,owner_phone=:owner_phone,latitude=:latitude,longitude=:longitude WHERE id=:id',d)
        audit(c,user,'listing details updated','property',pid)
    return {'id':pid,'title':title}


@app.post('/api/properties/{pid}/photos',status_code=201)
def add_property_photos(pid:int,images:list[UploadFile]=File(...),user=Depends(current_user)):
    try:
        with db() as c:
            editable_property(c,pid,user)
        photos=read_photos(images)
        with db(True) as c:
            editable_property(c,pid,user)
            count=c.execute('SELECT COUNT(*) FROM property_images WHERE property_id=?',(pid,)).fetchone()[0]
            if count+len(photos)>MAX_PROPERTY_PHOTOS:
                raise HTTPException(422,'A listing can have at most 10 photos. Remove a photo before adding more.')
            c.executemany('INSERT INTO property_images(property_id,data) VALUES(?,?)',[(pid,raw) for raw in photos])
            audit(c,user,'photos added','property',pid)
        return {'ok':True}
    finally:
        for image in images:
            image.file.close()


@app.get('/api/properties/{pid}/photos/{image_id}')
def get_property_photo(pid:int,image_id:int,user=Depends(current_user)):
    with db() as c:
        if not can_read_property(user,get_property(c,pid)):
            raise HTTPException(404,'Image not found')
        row=c.execute('SELECT data FROM property_images WHERE property_id=? AND id=?',(pid,image_id)).fetchone()
        if not row:
            raise HTTPException(404,'Image not found')
        return Response(content=row['data'],media_type='image/jpeg')


@app.put('/api/properties/{pid}/photos/{image_id}')
def replace_property_photo(pid:int,image_id:int,image:UploadFile=File(...),user=Depends(current_user)):
    try:
        with db() as c:
            editable_property(c,pid,user)
        raw=read_photo(image)
        with db(True) as c:
            editable_property(c,pid,user)
            if not c.execute('UPDATE property_images SET data=? WHERE property_id=? AND id=?',(raw,pid,image_id)).rowcount:
                raise HTTPException(404,'Image not found')
            audit(c,user,'photo replaced','property',pid)
        return {'ok':True}
    finally:
        image.file.close()


@app.delete('/api/properties/{pid}/photos/{image_id}')
def delete_property_photo(pid:int,image_id:int,user=Depends(current_user)):
    with db(True) as c:
        editable_property(c,pid,user)
        if not c.execute('DELETE FROM property_images WHERE property_id=? AND id=?',(pid,image_id)).rowcount:
            raise HTTPException(404,'Image not found')
        audit(c,user,'photo removed','property',pid)
    return {'ok':True}


class PublishIn(PropertyIn):
    owner_phone: str = Field(min_length=7,max_length=20,pattern=r'^\+?[0-9 ()-]{7,20}$')
    confirmed: Literal[True]


@app.post('/api/properties/{pid}/publish')
def publish_property(pid:int,data:PublishIn,user=Depends(require('properties.create'))):
    if data.minimum is None or data.minimum > data.asking:
        raise HTTPException(422,'Set a positive minimum no greater than the asking price')
    with db(True) as c:
        p=get_property(c,pid)
        if p['status']!='draft':
            raise HTTPException(409,'Only draft properties can be published')
        if data.owner_id != p['owner_id']:
            raise HTTPException(422,'Keep the submitting owner assigned to this property')
        owner=c.execute('SELECT name FROM users WHERE id=?',(p['owner_id'],)).fetchone()
        d=data.model_dump(exclude={'confirmed'})
        d.update(title=data.title or owner['name'],owner_name=owner['name'],id=pid)
        c.execute("UPDATE properties SET title=:title,area=:area,address=:address,type=:type,size=:size,asking=:asking,minimum=:minimum,description=:description,latitude=:latitude,longitude=:longitude,owner_name=:owner_name,owner_phone=:owner_phone,status='available' WHERE id=:id",d)
        audit(c,user,'confirmed owner details and published','property',pid)
    return {'id':pid,'status':'available'}


@app.get('/api/properties/{pid}/image')
def property_image(pid:int,user=Depends(current_user)):
    with db() as c:
        p = get_property(c,pid)
        if not can_read_property(user,p):
            raise HTTPException(404,'Image not found')
        row = c.execute('SELECT data FROM property_images WHERE property_id=? ORDER BY id LIMIT 1',(pid,)).fetchone()
        if not row:
            raise HTTPException(404,'Image not found')
        return Response(content=row['data'],media_type='image/jpeg')


class MinimumIn(BaseModel):
    minimum: int = Field(gt=0,le=100000000000)


@app.patch('/api/properties/{pid}/minimum')
def minimum(pid:int,data:MinimumIn,user=Depends(current_user)):
    with db(True) as c:
        p=get_property(c,pid)
        if not ('properties.manage' in user['permissions'] or (p['listed_by']==user['id'] and 'properties.create' in user['permissions'])):
            raise HTTPException(403,'Only the lister or manager can set the minimum')
        if p['status']!='available' or data.minimum>p['asking']:
            raise HTTPException(409,'Property must be available and minimum must not exceed asking price')
        c.execute('UPDATE properties SET minimum=? WHERE id=?',(data.minimum,pid))
        audit(c,user,'minimum updated','property',pid)
    return {'ok':True}


class QuoteIn(BaseModel):
    property_id: int
    buyer: str = Field(min_length=2,max_length=120)
    phone: str = Field(pattern=r'^\+?[0-9 ()-]{7,20}$')
    amount: int = Field(gt=0,le=100000000000)
    notes: str = Field(default='',max_length=2000)


@app.get('/api/quotes')
def quotes(user=Depends(current_user)):
    if not ({'quotes.create','quotes.read_all','quotes.approve'} & set(user['permissions'])):
        raise HTTPException(403,'Quote access required')
    with db() as c:
        rows=c.execute('SELECT q.*,p.title,p.area FROM quotes q JOIN properties p ON p.id=q.property_id ORDER BY q.created_at DESC').fetchall()
        return [dict(r)|{'agent':person_name(c,r['user_id'],user)} for r in rows if 'quotes.read_all' in user['permissions'] or 'quotes.approve' in user['permissions'] or r['user_id']==user['id']]


@app.post('/api/quotes',status_code=201)
def create_quote(data:QuoteIn,user=Depends(require('quotes.create'))):
    with db(True) as c:
        p=get_property(c,data.property_id)
        if not can_read_property(user,p): raise HTTPException(403,'Property access required')
        if p['status']!='available': raise HTTPException(409,'This property is no longer available')
        status='approved' if data.amount>p['minimum'] else 'pending'
        qid=c.execute('INSERT INTO quotes(property_id,user_id,buyer,phone,amount,status,notes,created_at) VALUES(:property_id,:user_id,:buyer,:phone,:amount,:status,:notes,:created_at)',data.model_dump()|{'user_id':user['id'],'status':status,'created_at':now()}).lastrowid
        audit(c,user,'auto-approved quote' if status=='approved' else 'submitted quote','quote',qid)
        return {'id':qid,'status':status}


class Decision(BaseModel):
    status: Literal['approved','rejected']


@app.patch('/api/quotes/{qid}')
def approve(qid:int,data:Decision,user=Depends(require('quotes.approve'))):
    with db(True) as c:
        q=c.execute('SELECT q.*,p.status property_status FROM quotes q JOIN properties p ON p.id=q.property_id WHERE q.id=?',(qid,)).fetchone()
        if not q: raise HTTPException(404,'Quote not found')
        if q['status']!='pending' or q['property_status']!='available': raise HTTPException(409,'Only pending quotes on available properties can be reviewed')
        c.execute('UPDATE quotes SET status=? WHERE id=?',(data.status,qid))
        audit(c,user,data.status,'quote',qid)
    return {'ok':True}


class VisitIn(BaseModel):
    property_id: int
    buyer: str = Field(min_length=2,max_length=120)
    phone: str = Field(pattern=r'^\+?[0-9 ()-]{7,20}$')
    scheduled_at: datetime
    notes: str = Field(default='',max_length=2000)


@app.get('/api/visits')
def visits(user=Depends(current_user)):
    if not ({'visits.create','visits.read_all'} & set(user['permissions'])): raise HTTPException(403,'Visit access required')
    with db() as c:
        rows=c.execute('SELECT v.*,p.title,p.area,p.address FROM visits v JOIN properties p ON p.id=v.property_id ORDER BY scheduled_at').fetchall()
        return [dict(r)|{'agent':person_name(c,r['user_id'],user)} for r in rows if 'visits.read_all' in user['permissions'] or r['user_id']==user['id']]


@app.post('/api/visits',status_code=201)
def create_visit(data:VisitIn,user=Depends(require('visits.create'))):
    if data.scheduled_at.tzinfo is None or data.scheduled_at<=datetime.now(timezone.utc):
        raise HTTPException(422,'Choose a future visit time with a timezone')
    with db(True) as c:
        p=get_property(c,data.property_id)
        if not can_read_property(user,p): raise HTTPException(403,'Property access required')
        if p['status']!='available': raise HTTPException(409,'Property is no longer available')
        time=data.scheduled_at.astimezone(timezone.utc)
        conflicts=c.execute("SELECT scheduled_at FROM visits WHERE user_id=? AND status='scheduled'",(user['id'],)).fetchall()
        if any(abs((datetime.fromisoformat(r[0])-time).total_seconds())<3600 for r in conflicts):
            raise HTTPException(409,'You already have a visit within an hour of this time')
        vid=c.execute('INSERT INTO visits(property_id,user_id,buyer,phone,scheduled_at,notes,created_at) VALUES(:property_id,:user_id,:buyer,:phone,:scheduled_at,:notes,:created_at)',data.model_dump()|{'user_id':user['id'],'scheduled_at':time.isoformat(),'created_at':now()}).lastrowid
        audit(c,user,'scheduled','visit',vid)
        return {'id':vid}


class VisitStatus(BaseModel):
    status: Literal['completed','cancelled']


@app.patch('/api/visits/{vid}')
def update_visit(vid:int,data:VisitStatus,user=Depends(current_user)):
    with db(True) as c:
        v=c.execute('SELECT * FROM visits WHERE id=?',(vid,)).fetchone()
        if not v: raise HTTPException(404,'Visit not found')
        if 'visits.read_all' not in user['permissions'] and not(v['user_id']==user['id'] and 'visits.create' in user['permissions']): raise HTTPException(403,'Visit access required')
        if v['status']!='scheduled': raise HTTPException(409,'Visit already closed')
        if data.status=='completed' and datetime.fromisoformat(v['scheduled_at'])>datetime.now(timezone.utc): raise HTTPException(409,'A future visit cannot be completed')
        c.execute('UPDATE visits SET status=? WHERE id=?',(data.status,vid))
        audit(c,user,data.status,'visit',vid)
    return {'ok':True}


class SettleIn(BaseModel):
    quote_id: int
    reference: str = Field(min_length=3,max_length=200)


@app.post('/api/sales',status_code=201)
def settle(data:SettleIn,user=Depends(require('sales.settle'))):
    with db(True) as c:
        q=c.execute('SELECT * FROM quotes WHERE id=?',(data.quote_id,)).fetchone()
        if not q: raise HTTPException(404,'Quote not found')
        p=get_property(c,q['property_id'])
        if q['status']!='approved' or p['status']!='available': raise HTTPException(409,'Select an approved quote on an available property')
        sid=c.execute('INSERT INTO sales(property_id,quote_id,amount,reference,settled_at) VALUES(?,?,?,?,?)',(p['id'],q['id'],q['amount'],data.reference,now())).lastrowid
        c.execute("UPDATE properties SET status='sold' WHERE id=?",(p['id'],))
        c.execute("UPDATE quotes SET status=CASE WHEN id=? THEN 'won' ELSE 'closed' END WHERE property_id=?",(q['id'],p['id']))
        c.execute("UPDATE visits SET status='cancelled' WHERE property_id=? AND status='scheduled'",(p['id'],))
        audit(c,user,'settled','sale',sid)
        return {'id':sid}


def get_sale(c,sid):
    row=c.execute('SELECT * FROM sales WHERE id=?',(sid,)).fetchone()
    if not row: raise HTTPException(404,'Sale not found')
    return dict(row)


@app.get('/api/distributions')
def distributions(user=Depends(require('distributions.read'))):
    with db() as c:
        rows=c.execute('SELECT s.*,p.title,p.area FROM sales s JOIN properties p ON p.id=s.property_id ORDER BY settled_at DESC').fetchall()
        result=[]
        for row in rows:
            s=dict(row)
            s['available']=None if s['reserve'] is None else s['amount']-s['reserve']
            s['contributions']=[dict(r)|{'name':person_name(c,r['user_id'],user)} for r in c.execute('SELECT * FROM contributions WHERE sale_id=?',(s['id'],))]
            s['allocations']=[dict(r)|{'name':person_name(c,r['user_id'],user)} for r in c.execute('SELECT * FROM allocations WHERE sale_id=?',(s['id'],))]
            result.append(s)
        return result


class ReserveIn(BaseModel):
    reserve: int = Field(ge=0,le=100000000000)


@app.put('/api/distributions/{sid}/reserve')
def reserve(sid:int,data:ReserveIn,user=Depends(require('distributions.reserve'))):
    if not is_master(user): raise HTTPException(403,'Restricted action')
    with db(True) as c:
        s=get_sale(c,sid)
        if s['status']=='released' or data.reserve>s['amount']: raise HTTPException(409,'Reserve must fit the sale amount and allocation must not be released')
        c.execute("UPDATE sales SET reserve=?,status='evaluating' WHERE id=?",(data.reserve,sid))
        audit(c,user,'reserve set','sale',sid)
    return {'ok':True}


class ContributionIn(BaseModel):
    user_id: int
    points: int = Field(gt=0,le=10000)
    reason: str = Field(min_length=5,max_length=1000)


@app.put('/api/distributions/{sid}/contributions')
def contribution(sid:int,data:ContributionIn,user=Depends(require('distributions.evaluate'))):
    with db(True) as c:
        s=get_sale(c,sid)
        if s['status']=='released': raise HTTPException(409,'Released allocations are immutable')
        target=c.execute("SELECT id FROM users WHERE id=? AND active=1 AND NOT EXISTS(SELECT 1 FROM user_roles WHERE user_id=users.id AND role='master')",(data.user_id,)).fetchone()
        if not target: raise HTTPException(404,'Contributor not found')
        c.execute('INSERT INTO contributions(sale_id,user_id,points,reason) VALUES(?,?,?,?) ON CONFLICT(sale_id,user_id) DO UPDATE SET points=excluded.points,reason=excluded.reason',(sid,data.user_id,data.points,data.reason))
        audit(c,user,'contribution evaluated','sale',sid)
    return {'ok':True}


@app.delete('/api/distributions/{sid}/contributions/{uid}')
def remove_contribution(sid:int,uid:int,user=Depends(require('distributions.evaluate'))):
    with db(True) as c:
        if get_sale(c,sid)['status']=='released': raise HTTPException(409,'Released allocations are immutable')
        c.execute('DELETE FROM contributions WHERE sale_id=? AND user_id=?',(sid,uid))
        audit(c,user,'contribution removed','sale',sid)
    return {'ok':True}


@app.post('/api/distributions/{sid}/release')
def release(sid:int,user=Depends(require('distributions.release'))):
    if not is_master(user): raise HTTPException(403,'Restricted action')
    with db(True) as c:
        s=get_sale(c,sid)
        if s['status']!='evaluating' or s['reserve'] is None: raise HTTPException(409,'Set the reserve before releasing an allocation')
        rows=c.execute('SELECT * FROM contributions WHERE sale_id=? ORDER BY user_id',(sid,)).fetchall()
        if not rows: raise HTTPException(409,'Evaluate at least one contribution first')
        pool=s['amount']-s['reserve']; total=sum(r['points'] for r in rows)
        amounts=[pool*r['points']//total for r in rows]
        # Largest-remainder allocation: exact conservation of whole rupees.
        ranking=sorted(range(len(rows)),key=lambda i: (-(pool*rows[i]['points']%total),rows[i]['user_id']))
        for i in ranking[:pool-sum(amounts)]: amounts[i]+=1
        for r,amount in zip(rows,amounts):
            c.execute('INSERT INTO allocations(sale_id,user_id,amount,created_at) VALUES(?,?,?,?)',(sid,r['user_id'],amount,now()))
        c.execute("UPDATE sales SET status='released' WHERE id=?",(sid,))
        audit(c,user,'allocation released','sale',sid)
    return {'ok':True,'message':'Allocation recorded. No bank transfer was made.'}


@app.get('/api/people')
def people(user=Depends(current_user)):
    if not ({'users.manage','properties.create','distributions.evaluate'} & set(user['permissions'])): raise HTTPException(403,'Directory access required')
    with db() as c:
        return [dict(r) for r in c.execute("SELECT id,name FROM users WHERE active=1 AND NOT EXISTS(SELECT 1 FROM user_roles WHERE user_id=users.id AND role='master') ORDER BY name")]


@app.get('/api/owners')
def owners(user=Depends(require('properties.create'))):
    with db() as c:
        return [dict(r) for r in c.execute("SELECT id,name FROM users WHERE active=1 AND EXISTS(SELECT 1 FROM user_roles WHERE user_id=users.id AND role='property owner') AND NOT EXISTS(SELECT 1 FROM user_roles WHERE user_id=users.id AND role='master') ORDER BY name")]


@app.get('/api/users')
def users(user=Depends(require('users.manage'))):
    with db() as c:
        result=[]
        for r in c.execute('SELECT id,name,email,active,invited FROM users ORDER BY name'):
            roles=[x[0] for x in c.execute('SELECT role FROM user_roles WHERE user_id=?',(r['id'],))]
            if 'master' in roles and not is_master(user): continue
            result.append(dict(r)|{'roles':roles})
        return result


@app.get('/api/roles')
def roles(user=Depends(require('users.manage'))):
    with db() as c:
        return [{'name':r['name'],'permissions':json.loads(r['permissions']),'builtin':r['name'] in ROLES,'assigned_count':c.execute('SELECT COUNT(*) FROM user_roles WHERE role=?',(r['name'],)).fetchone()[0]} for r in c.execute('SELECT * FROM roles ORDER BY name') if r['name']!='master' or is_master(user)]


class UserIn(BaseModel):
    name: str = Field(min_length=2,max_length=120)
    email: str = Field(pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$',max_length=200)
    password: str = Field(min_length=12,max_length=200)
    roles: list[str] = Field(min_length=1,max_length=20)


class UserUpdate(BaseModel):
    roles: list[str] = Field(min_length=1,max_length=20)
    active: bool = True


def validate_roles(c,roles,user):
    for name in roles:
        r=c.execute('SELECT permissions FROM roles WHERE name=?',(name,)).fetchone()
        if not r or (name=='master' and not is_master(user)): raise HTTPException(403,'Role is unavailable')
        if not set(json.loads(r[0])).issubset(set(user['permissions'])): raise HTTPException(403,'You cannot grant permissions you do not have')


@app.post('/api/users',status_code=201)
def create_user(data:UserIn,user=Depends(require('users.manage'))):
    if APP_ENV != 'local' and data.password == 'BhoomiDemo2026!':
        raise HTTPException(422,'Choose a private password instead of the shared demo password')
    with db(True) as c:
        validate_roles(c,data.roles,user)
        if c.execute('SELECT 1 FROM users WHERE email=?',(data.email.lower(),)).fetchone(): raise HTTPException(409,'Email already exists')
        uid=c.execute('INSERT INTO users(name,email,password) VALUES(?,?,?)',(data.name,data.email.lower(),password_hash(data.password))).lastrowid
        c.executemany('INSERT INTO user_roles VALUES(?,?)',[(uid,r) for r in set(data.roles)])
        audit(c,user,'created','user',uid)
    return {'id':uid}


@app.patch('/api/users/{uid}')
def update_user(uid:int,data:UserUpdate,user=Depends(require('users.manage'))):
    with db(True) as c:
        target=c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
        if not target: raise HTTPException(404,'User not found')
        old_roles=[r[0] for r in c.execute('SELECT role FROM user_roles WHERE user_id=?',(uid,))]
        if 'master' in old_roles and not is_master(user): raise HTTPException(404,'User not found')
        if uid==user['id']: raise HTTPException(409,'Ask another authorized administrator to change your access')
        validate_roles(c,old_roles,user)
        validate_roles(c,data.roles,user)
        if 'master' in old_roles and ('master' not in data.roles or not data.active):
            count=c.execute("SELECT COUNT(*) FROM users JOIN user_roles ON user_id=id WHERE role='master' AND active=1").fetchone()[0]
            if count<=1: raise HTTPException(409,'At least one active privileged owner is required')
        c.execute('DELETE FROM user_roles WHERE user_id=?',(uid,))
        c.executemany('INSERT INTO user_roles VALUES(?,?)',[(uid,r) for r in set(data.roles)])
        c.execute('UPDATE users SET active=? WHERE id=?',(data.active,uid))
        accounts.invalidate(c,uid)
        audit(c,user,'access updated','user',uid)
    return {'ok':True}


class RoleIn(BaseModel):
    name: str = Field(pattern=r'^[a-z][a-z ]{2,39}$')
    permissions: list[str] = Field(min_length=1)


@app.post('/api/roles',status_code=201)
def create_role(data:RoleIn,user=Depends(require('roles.manage'))):
    if data.name=='master' or not set(data.permissions).issubset(set(user['permissions'])-{'distributions.reserve','distributions.release'}): raise HTTPException(403,'Some permissions are unavailable')
    with db(True) as c:
        if c.execute('SELECT 1 FROM roles WHERE name=?',(data.name,)).fetchone(): raise HTTPException(409,'Role already exists')
        c.execute('INSERT INTO roles VALUES(?,?)',(data.name,json.dumps(sorted(set(data.permissions)))))
        audit(c,user,'role created','role',0)
    return {'ok':True}



def mutable_role(c,name,user):
    row=c.execute('SELECT * FROM roles WHERE name=?',(name,)).fetchone()
    if not row: raise HTTPException(404,'Role not found')
    if name in ROLES: raise HTTPException(409,'Built-in roles cannot be edited or deleted. Create a custom role instead.')
    validate_roles(c,[name],user)
    members=[r[0] for r in c.execute('SELECT user_id FROM user_roles WHERE role=?',(name,))]
    if user['id'] in members: raise HTTPException(409,'Ask another authorized administrator to edit a role assigned to you')
    for uid in members:
        validate_roles(c,[r[0] for r in c.execute('SELECT role FROM user_roles WHERE user_id=?',(uid,))],user)
    return members


@app.put('/api/roles/{name}')
def edit_role(name:str,data:RoleIn,user=Depends(require('roles.manage'))):
    if data.name in ROLES or not set(data.permissions).issubset(set(user['permissions'])-{'distributions.reserve','distributions.release'}):
        raise HTTPException(403,'Some permissions or this role name are unavailable')
    with db(True) as c:
        members=mutable_role(c,name,user)
        permissions=json.dumps(sorted(set(data.permissions)))
        if data.name!=name:
            if c.execute('SELECT 1 FROM roles WHERE name=?',(data.name,)).fetchone():raise HTTPException(409,'Role already exists')
            c.execute('INSERT INTO roles VALUES(?,?)',(data.name,permissions))
            c.execute('UPDATE user_roles SET role=? WHERE role=?',(data.name,name))
            c.execute('DELETE FROM roles WHERE name=?',(name,))
        else:c.execute('UPDATE roles SET permissions=? WHERE name=?',(permissions,name))
        for uid in members: accounts.invalidate(c,uid)
        audit(c,user,f'role updated: {name} → {data.name}','role',0)
    return {'ok':True}


@app.delete('/api/roles/{name}')
def delete_role(name:str,user=Depends(require('roles.manage'))):
    with db(True) as c:
        members=mutable_role(c,name,user)
        if members:raise HTTPException(409,'Reassign all users of this role before deleting it, including inactive accounts')
        c.execute('DELETE FROM roles WHERE name=?',(name,))
        audit(c,user,f'role deleted: {name}','role',0)
    return {'ok':True}


@app.get('/api/analytics')
def analytics(user=Depends(require('analytics.read'))):
    with db() as c:
        props=[dict(r) for r in c.execute("SELECT * FROM properties WHERE status!='draft'")]
        sales=[dict(r) for r in c.execute('SELECT * FROM sales')]
        quotes=[dict(r) for r in c.execute('SELECT * FROM quotes')]
        areas=[]
        for area in sorted({p['area'] for p in props}):
            ids={p['id'] for p in props if p['area']==area}
            local=[s for s in sales if s['property_id'] in ids]
            areas.append({'area':area,'listings':len(ids),'sold':len(local),'revenue':sum(s['amount'] for s in local),'quotes':sum(q['property_id'] in ids for q in quotes)})
        months=[]
        today=datetime.now(timezone.utc)
        for offset in range(5,-1,-1):
            idx=today.year*12+today.month-1-offset
            key=f'{idx//12:04d}-{idx%12+1:02d}'
            months.append({'month':key,'revenue':sum(s['amount'] for s in sales if s['settled_at'].startswith(key))})
        team=[]
        for u in c.execute("SELECT id,name FROM users WHERE active=1 AND EXISTS(SELECT 1 FROM user_roles WHERE user_id=users.id AND role='sales person') AND NOT EXISTS(SELECT 1 FROM user_roles WHERE user_id=users.id AND role='master')"):
            own=[q for q in quotes if q['user_id']==u['id']]
            team.append(dict(u)|{'quotes':len(own),'won':sum(q['status']=='won' for q in own),'revenue':sum(q['amount'] for q in own if q['status']=='won'),'points':c.execute('SELECT COALESCE(SUM(points),0) FROM contributions WHERE user_id=?',(u['id'],)).fetchone()[0]})
        return {'total_properties':len(props),'active_properties':sum(p['status']=='available' for p in props),'sold':len(sales),'revenue':sum(s['amount'] for s in sales),'pipeline':sum(p['asking'] for p in props if p['status']=='available'),'pending_quotes':sum(q['status']=='pending' for q in quotes),'scheduled_visits':c.execute("SELECT COUNT(*) FROM visits WHERE status='scheduled'").fetchone()[0],'conversion':round(len(sales)/len(props)*100,1) if props else 0,'areas':areas,'months':months,'team':team,'stale':[{'id':p['id'],'title':p['title'],'days':(today-datetime.fromisoformat(p['created_at'])).days} for p in props if p['status']=='available' and (today-datetime.fromisoformat(p['created_at'])).days>=30]}


@app.get('/api/activity')
def activity(user=Depends(require('analytics.read'))):
    with db() as c:
        return [dict(r)|{'actor':person_name(c,r['actor_id'],user)} for r in c.execute("SELECT * FROM audit WHERE NOT EXISTS(SELECT 1 FROM user_roles WHERE user_id=audit.actor_id AND role='master') ORDER BY id DESC LIMIT 20")]


@app.get('/health')
def health():
    with db() as c: c.execute('SELECT 1')
    return {'status':'ok'}


app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')


@app.get('/')
def index():
    return FileResponse(ROOT/'static'/'index.html')


# Register account endpoints after shared permission helpers have been defined.
import sys
accounts.register(sys.modules[__name__])
