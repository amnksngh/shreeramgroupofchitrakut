import json
import sqlite3
from app import main
from test_workflows import client, login, quote
from test_listing_details import listing, photo, upload


def gallery(client,pid):
    return next(p for p in client.get('/api/properties').json() if p['id']==pid)['photos']


def files(count=1):
    return [('images',('photo.png',photo(),'image/png')) for _ in range(count)]


def test_edit_permissions_validation_and_quote_preservation(client):
    login(client,'priya')
    payload=listing(title='Editable home')
    pid=client.post('/api/properties',json=payload).json()['id']
    q=quote(client,pid=pid,amount=4100000).json()
    edit=payload|{'title':'Updated home','asking':6000000,'minimum':5000000,'latitude':25,'longitude':80,'description':'Updated details'}
    assert client.put(f'/api/properties/{pid}',json=edit).status_code==200
    assert next(x for x in client.get('/api/quotes').json() if x['id']==q['id'])['status']=='approved'
    for who in ['rahul','owner','accounts']:
        login(client,who)
        assert client.put(f'/api/properties/{pid}',json=edit).status_code==403
        assert client.post(f'/api/properties/{pid}/photos',files=files()).status_code==403
    login(client)
    assert client.put(f'/api/properties/{pid}',json=edit|{'minimum':7000000}).status_code==422
    assert client.put(f'/api/properties/{pid}',json=edit|{'owner_id':2}).status_code==422
    assert client.put(f'/api/properties/{pid}',json=edit|{'longitude':None}).status_code==422
    assert client.put(f'/api/properties/{pid}',json=edit|{'owner_id':None,'owner_name':'New owner','title':''}).status_code==200
    p=next(p for p in client.get('/api/properties').json() if p['id']==pid)
    assert p['title']=='New owner' and p['latitude']==25 and p['description']=='Updated details'
    with main.db(True) as c: c.execute("UPDATE properties SET status='sold' WHERE id=?",(pid,))
    assert client.put(f'/api/properties/{pid}',json=edit).status_code==409
    assert client.post(f'/api/properties/{pid}/photos',files=files()).status_code==409


def test_gallery_create_replace_remove_and_access(client):
    login(client)
    r=client.post('/api/properties/with-images',data={'payload':json.dumps(listing())},files=files(3))
    assert r.status_code==201,r.text
    pid=r.json()['id']; photos=gallery(client,pid)
    assert len(photos)==3
    original=client.get(photos[0]['url']).content
    assert client.get(f'/api/properties/{pid}/image').content==original
    assert client.put(photos[0]['url'],files={'image':('bad.png',b'invalid')}).status_code==422
    assert client.get(photos[0]['url']).content==original
    assert client.put(photos[0]['url'],files={'image':('new.png',photo('JPEG'))}).status_code==200
    assert [p['id'] for p in gallery(client,pid)]==[p['id'] for p in photos]
    login(client,'owner')
    assert all(client.get(p['url']).status_code==200 for p in photos)
    assert client.delete(photos[0]['url']).status_code==403
    assert client.put(photos[0]['url'],files={'image':('new.png',photo())}).status_code==403
    login(client)
    other=client.post('/api/properties',json=listing(owner_id=None,title='Other listing')).json()['id']
    assert client.delete(f'/api/properties/{other}/photos/{photos[0]["id"]}').status_code==404
    assert client.delete(photos[0]['url']).status_code==200
    assert client.get(f'/api/properties/{pid}/image').content==client.get(photos[1]['url']).content
    for p in photos[1:]: assert client.delete(p['url']).status_code==200
    assert gallery(client,pid)==[]
    assert client.get(f'/api/properties/{pid}/image').status_code==404
    client.post('/api/auth/logout')
    assert client.get(photos[0]['url']).status_code==401


def test_gallery_batch_atomicity_and_limit(client):
    login(client)
    pid=upload(client,listing()).json()['id']
    bad=files()+[('images',('bad.png',b'bad','image/png'))]
    assert client.post(f'/api/properties/{pid}/photos',files=bad).status_code==422
    assert len(gallery(client,pid))==1
    assert client.post(f'/api/properties/{pid}/photos',files=files(9)).status_code==201
    assert client.post(f'/api/properties/{pid}/photos',files=files()).status_code==422
    assert len(gallery(client,pid))==10
    before=len(client.get('/api/properties').json())
    assert client.post('/api/properties/with-images',data={'payload':json.dumps(listing())},files=bad).status_code==422
    assert client.post('/api/properties/with-images',data={'payload':json.dumps(listing())},files=files(11)).status_code==422
    assert len(client.get('/api/properties').json())==before


def test_legacy_gallery_migration_preserves_bytes(client):
    login(client)
    pid=upload(client,listing()).json()['id']
    original=client.get(f'/api/properties/{pid}/image').content
    with main.db(True) as c:
        c.execute('ALTER TABLE property_images RENAME TO new_images')
        c.execute('CREATE TABLE property_images(property_id INTEGER PRIMARY KEY REFERENCES properties(id),data BLOB NOT NULL)')
        c.execute('INSERT INTO property_images SELECT property_id,data FROM new_images')
        c.execute('DROP TABLE new_images')
    main.init_db();main.init_db()
    assert len(gallery(client,pid))==1
    assert client.get(gallery(client,pid)[0]['url']).content==original
    assert client.post(f'/api/properties/{pid}/photos',files=files()).status_code==201


def test_drafts_and_sold_photos_are_locked_and_private(client):
    login(client,'owner')
    r=client.post('/api/properties/with-images',data={'payload':json.dumps(listing(owner_phone='9876543210'))},files=files(2))
    assert r.status_code==201
    pid=r.json()['id'];photos=gallery(client,pid)
    login(client,'accounts')
    assert client.get(photos[0]['url']).status_code==404
    login(client)
    assert client.put(f'/api/properties/{pid}',json=listing()).status_code==409
    assert client.delete(photos[0]['url']).status_code==409
    assert client.post(f'/api/properties/{pid}/publish',json=listing(owner_phone='9876543210',confirmed=True)).status_code==200
    with main.db(True) as c: c.execute("UPDATE properties SET status='sold' WHERE id=?",(pid,))
    assert client.delete(photos[0]['url']).status_code==409
    assert client.put(photos[0]['url'],files={'image':('new.png',photo())}).status_code==409
    assert len(gallery(client,pid))==2
