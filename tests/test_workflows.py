from datetime import datetime,timedelta,timezone
import pytest
from fastapi.testclient import TestClient
from app import main

@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(main,'DB_PATH',str(tmp_path/'test.db'))
    monkeypatch.setattr(main,'DEMO',True)
    with TestClient(main.app) as c:
        yield c

def login(c,who='admin'):
    r=c.post('/api/auth/login',json={'email':who+'@bhoomi.demo','password':'BhoomiDemo2026!'})
    assert r.status_code==200,r.text
    return r.json()

def quote(c,amount=8200000,pid=1):
    return c.post('/api/quotes',json={'property_id':pid,'buyer':'Test Buyer','phone':'9876543210','amount':amount,'notes':'Ready to discuss'})

def test_auth_cookie_logout_and_csrf(client):
    assert client.get('/api/properties').status_code==401
    r=client.post('/api/auth/login',json={'email':'admin@bhoomi.demo','password':'wrong'})
    assert r.status_code==401
    login(client)
    assert client.cookies.get('bhoomi_session')
    assert client.post('/api/auth/logout',headers={'Origin':'https://evil.example'}).status_code==403
    assert client.get('/api/me').status_code==200
    assert client.post('/api/auth/logout').status_code==200
    assert client.get('/api/me').status_code==401

def test_master_hidden_and_escalation_denied(client):
    login(client)
    assert all('master' not in u['roles'] for u in client.get('/api/users').json())
    assert all(r['name']!='master' for r in client.get('/api/roles').json())
    assert client.patch('/api/users/2',json={'roles':['admin'],'active':True}).status_code==404
    assert client.post('/api/users',json={'name':'Bad Admin','email':'bad@example.com','password':'LongPassword123','roles':['master']}).status_code==403
    assert client.post('/api/roles',json={'name':'secret owner','permissions':['distributions.reserve']}).status_code==403
    assert client.put('/api/distributions/1/reserve',json={'reserve':100}).status_code==403
    assert client.post('/api/distributions/1/release').status_code==403

def test_role_union_and_session_revocation(client):
    login(client)
    r=client.post('/api/users',json={'name':'Mixed Role','email':'mixed@example.com','password':'LongPassword123','roles':['blogger','receptionist']})
    assert r.status_code==201
    uid=r.json()['id']
    client.post('/api/auth/login',json={'email':'mixed@example.com','password':'LongPassword123'})
    old_cookie=client.cookies.get('bhoomi_session')
    p=client.get('/api/me').json()['permissions']
    assert set(p)=={'properties.read','visits.create','visits.read_all'}
    assert quote(client).status_code==403
    login(client)
    assert client.patch('/api/users/'+str(uid),json={'roles':['blogger'],'active':False}).status_code==200
    client.cookies.clear();client.cookies.set('bhoomi_session',old_cookie)
    assert client.get('/api/me').status_code==401

def test_quote_threshold_and_visibility(client):
    login(client,'priya')
    assert quote(client,7800001).json()['status']=='approved'
    q=quote(client,7800000)
    assert q.json()['status']=='pending'
    assert quote(client,7799999).json()['status']=='pending'
    assert quote(client,-1).status_code==422
    assert client.patch('/api/quotes/'+str(q.json()['id']),json={'status':'approved'}).status_code==403
    assert all(q['user_id']==3 for q in client.get('/api/quotes').json())
    assert client.get('/api/analytics').status_code==403
    assert client.get('/api/users').status_code==403
    login(client)
    assert client.patch('/api/quotes/'+str(q.json()['id']),json={'status':'approved'}).status_code==200

def test_owner_scope_and_minimum(client):
    login(client,'owner')
    assert len(client.get('/api/properties').json())==8
    assert all('minimum' not in p for p in client.get('/api/properties').json())
    assert client.get('/api/quotes').status_code==403
    assert client.get('/api/visits').status_code==403
    assert client.patch('/api/properties/1/minimum',json={'minimum':100}).status_code==403
    with main.db(True) as db: db.execute('UPDATE properties SET owner_id=NULL WHERE id=1')
    assert len(client.get('/api/properties').json())==7
    login(client,'rahul')
    assert client.patch('/api/properties/1/minimum',json={'minimum':100}).status_code==403
    login(client,'priya')
    assert client.patch('/api/properties/1/minimum',json={'minimum':8000000}).status_code==200

def test_visits_validation_conflict_and_ownership(client):
    login(client,'priya')
    start=datetime.now(timezone.utc)+timedelta(days=5)
    payload={'property_id':1,'buyer':'Test Buyer','phone':'9876543210','scheduled_at':start.isoformat()}
    r=client.post('/api/visits',json=payload)
    assert r.status_code==201,r.text
    assert client.post('/api/visits',json=payload).status_code==409
    assert client.patch('/api/visits/'+str(r.json()['id']),json={'status':'completed'}).status_code==409
    payload['scheduled_at']=(datetime.now(timezone.utc)-timedelta(days=1)).isoformat()
    assert client.post('/api/visits',json=payload).status_code==422
    login(client,'rahul')
    assert client.patch('/api/visits/'+str(r.json()['id']),json={'status':'cancelled'}).status_code==403

def test_settlement_locks_property_and_is_not_repeatable(client):
    login(client)
    r=client.post('/api/sales',json={'quote_id':1,'reference':'BANK-001'})
    assert r.status_code==201,r.text
    assert client.post('/api/sales',json={'quote_id':1,'reference':'BANK-001'}).status_code==409
    assert quote(client).status_code==409
    assert next(p for p in client.get('/api/properties').json() if p['id']==1)['status']=='sold'
    assert all(v['status']=='cancelled' for v in client.get('/api/visits').json() if v['property_id']==1)
    qs=[q for q in client.get('/api/quotes').json() if q['property_id']==1]
    assert {q['status'] for q in qs}=={'won','closed'}

def test_distribution_exact_conservation_and_immutability(client):
    login(client,'master')
    assert client.post('/api/distributions/1/release').status_code==409
    assert client.put('/api/distributions/1/reserve',json={'reserve':10800001}).status_code==409
    assert client.put('/api/distributions/1/reserve',json={'reserve':10000001}).status_code==200
    assert client.put('/api/distributions/1/contributions',json={'user_id':4,'points':31,'reason':'Negotiation and viewings'}).status_code==200
    assert client.post('/api/distributions/1/release').status_code==200
    s=next(x for x in client.get('/api/distributions').json() if x['id']==1)
    assert sum(a['amount'] for a in s['allocations'])+s['reserve']==s['amount']
    assert client.post('/api/distributions/1/release').status_code==409
    assert client.put('/api/distributions/1/reserve',json={'reserve':0}).status_code==409
    assert client.put('/api/distributions/1/contributions',json={'user_id':4,'points':10,'reason':'Changed reason'}).status_code==409
    assert client.delete('/api/distributions/1/contributions/4').status_code==409

def test_create_property_custom_role_and_analytics(client):
    login(client)
    p={'title':'New Residential Plot','area':'Karwi','address':'Near town centre','type':'Plot','size':1000,'asking':1000000,'minimum':900000,'description':'A test listing','owner_id':6}
    r=client.post('/api/properties',json=p)
    assert r.status_code==201,r.text
    assert client.get('/api/properties?q=New%20Residential&type=Plot').json()[0]['id']==r.json()['id']
    p['minimum']=2000000
    assert client.post('/api/properties',json=p).status_code==422
    assert client.post('/api/roles',json={'name':'listing assistant','permissions':['properties.read','properties.create']}).status_code==201
    a=client.get('/api/analytics').json()
    assert a['revenue']==14100000
    assert a['sold']==2
    assert len(a['months'])==6

def test_login_throttle(client):
    for _ in range(10):
        assert client.post('/api/auth/login',json={'email':'admin@bhoomi.demo','password':'bad'}).status_code==401
    assert client.post('/api/auth/login',json={'email':'admin@bhoomi.demo','password':'BhoomiDemo2026!'}).status_code==429
