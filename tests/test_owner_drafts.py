from test_workflows import client, login, quote
from test_listing_details import listing, upload
from app import main


def test_owner_draft_review_publish_and_visibility(client):
    login(client,'owner')
    payload=listing(owner_phone='9876543210')
    payload.pop('minimum')
    r=upload(client,payload)
    assert r.status_code==201,r.text
    pid=r.json()['id']
    assert r.json()['status']=='draft'
    p=next(p for p in client.get('/api/properties').json() if p['id']==pid)
    assert p['owner_id']==6 and p['title']=='Suresh Mishra'
    assert client.get(p['image_url']).status_code==200
    publish=payload|{'minimum':4000000,'confirmed':True}
    assert client.post(f'/api/properties/{pid}/publish',json=publish).status_code==403
    assert client.post('/api/properties',json=payload|{'owner_id':3}).status_code==403
    login(client,'accounts')
    assert pid not in [p['id'] for p in client.get('/api/properties').json()]
    assert client.get(f'/api/properties/{pid}/image').status_code==404
    login(client,'priya')
    assert pid in [p['id'] for p in client.get('/api/properties').json()]
    assert quote(client,pid=pid).status_code==409
    assert client.post(f'/api/properties/{pid}/publish',json=publish|{'confirmed':False}).status_code==422
    assert client.post(f'/api/properties/{pid}/publish',json=publish|{'owner_id':3}).status_code==422
    assert client.post(f'/api/properties/{pid}/publish',json=publish|{'address':'Verified road, Karwi'}).status_code==200
    assert client.post(f'/api/properties/{pid}/publish',json=publish).status_code==409
    assert quote(client,pid=pid).status_code==201
    login(client,'accounts')
    p=next(p for p in client.get('/api/properties').json() if p['id']==pid)
    assert p['address']=='Verified road, Karwi' and p['status']=='available'


def test_draft_not_counted_in_sales_analytics_and_contact_required(client):
    login(client)
    before=client.get('/api/analytics').json()['total_properties']
    login(client,'owner')
    assert client.post('/api/properties',json=listing()).status_code==422
    assert client.post('/api/properties',json=listing(owner_phone='9876543210')).status_code==201
    login(client)
    assert client.get('/api/analytics').json()['total_properties']==before
