import json
import sqlite3
from io import BytesIO

import pytest
from PIL import Image
from fastapi.testclient import TestClient

from app import main
from app import images
from test_workflows import client, login


def listing(**changes):
    return {'type':'Plot','area':'Karwi','address':'Sample road, Karwi','size':1800,
            'asking':4500000,'minimum':4000000,'owner_id':6, **changes}


def photo(fmt='PNG'):
    data = BytesIO()
    im = Image.new('RGB',(120,80),'#174e43')
    exif = Image.Exif()
    exif[274] = 6  # Rotate portrait on normalization.
    exif[315] = 'Private camera metadata'
    kwargs = {'exif':exif} if fmt in ('JPEG','PNG','WEBP','TIFF','HEIF','AVIF') else {}
    im.save(data,format=fmt,**kwargs)
    return data.getvalue()


def upload(c,payload,raw=None):
    return c.post('/api/properties/with-image',data={'payload':json.dumps(payload)},
                  files={'image':('property-photo',photo() if raw is None else raw,'application/octet-stream')})


def test_default_title_and_owner_source(client):
    login(client)
    for blank in ({},{'title':''},{'title':'   '}):
        r=client.post('/api/properties',json=listing(owner_name='Incorrect supplied name',**blank))
        assert r.status_code==201,r.text
        assert r.json()['title']=='Suresh Mishra'
    r=client.post('/api/properties',json=listing(title='  A custom name  '))
    assert r.json()['title']=='A custom name'
    r=client.post('/api/properties',json=listing(owner_id=None,owner_name='  New Property Owner  '))
    assert r.status_code==201 and r.json()['title']=='New Property Owner'
    assert client.post('/api/properties',json=listing(owner_id=None,owner_name=' ')).status_code==422
    assert client.post('/api/properties',json=listing(owner_id=2)).status_code==422
    # The unlinked owner's name never grants account access.
    login(client,'owner')
    assert not any(p['title']=='New Property Owner' for p in client.get('/api/properties').json())


@pytest.mark.parametrize('coords',[
    {'latitude':91,'longitude':80}, {'latitude':25,'longitude':181},
    {'latitude':-91,'longitude':80}, {'latitude':25,'longitude':-181},
    {'latitude':25}, {'longitude':80}, {'latitude':'NaN','longitude':80},
])
def test_invalid_coordinate_pairs_rejected(client,coords):
    login(client)
    assert client.post('/api/properties',json=listing(**coords)).status_code==422


def test_manual_coordinates_persist_including_zero(client):
    login(client)
    for lat,lon in [(25.200123,80.900456),(0,0),(-90,-180),(90,180)]:
        r=client.post('/api/properties',json=listing(latitude=lat,longitude=lon))
        assert r.status_code==201,r.text
        saved=next(p for p in client.get('/api/properties').json() if p['id']==r.json()['id'])
        assert (saved['latitude'],saved['longitude'])==(lat,lon)
        assert saved['image_url'] is None
    main.init_db()  # Existing listings survive repeated startup/migration.
    assert len(client.get('/api/properties').json())==12


@pytest.mark.parametrize('fmt',['JPEG','PNG','WEBP','GIF','BMP','TIFF','HEIF','AVIF'])
def test_photo_formats_and_authenticated_delivery(client,fmt):
    login(client)
    r=upload(client,listing(latitude=25.2,longitude=80.9),photo(fmt))
    assert r.status_code==201,r.text
    pid=r.json()['id']
    p=next(p for p in client.get('/api/properties').json() if p['id']==pid)
    assert p['image_url']==f'/api/properties/{pid}/image'
    fetched=client.get(p['image_url'])
    assert fetched.status_code==200 and fetched.headers['content-type']=='image/jpeg'
    assert fetched.headers['cache-control']=='no-store'
    with Image.open(BytesIO(fetched.content)) as im:
        assert im.format=='JPEG'
        assert not im.getexif()
        if fmt in ('JPEG','PNG','WEBP','AVIF'): assert im.size==(80,120)
        # The HEIF encoder normalizes the EXIF orientation tag to 1.
        if fmt == 'HEIF': assert im.size==(120,80)
    login(client,'owner')
    assert client.get(p['image_url']).status_code==200
    with main.db(True) as c: c.execute('UPDATE properties SET owner_id=NULL WHERE id=?',(pid,))
    assert client.get(p['image_url']).status_code==404
    client.post('/api/auth/logout')
    assert client.get(p['image_url']).status_code==401


def test_invalid_image_or_payload_never_creates_partial_listing(client,monkeypatch):
    login(client)
    count=len(client.get('/api/properties').json())
    for raw in [b'',b'not an image',b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>']:
        assert upload(client,listing(),raw).status_code==422
    assert upload(client,listing(latitude=91,longitude=80)).status_code==422
    monkeypatch.setattr(images,'MAX_UPLOAD_BYTES',100)
    assert upload(client,listing(),b'x'*101).status_code==413
    assert len(client.get('/api/properties').json())==count
    with main.db() as c: assert c.execute('SELECT COUNT(*) FROM property_images').fetchone()[0]==0


def test_image_endpoint_cannot_bypass_listing_permission(client):
    login(client,'owner')
    assert upload(client,listing()).status_code==422  # Owner contact is required for drafts


def test_upgrade_old_database_keeps_existing_listing(client):
    login(client)
    with main.db(True) as c:
        c.execute('ALTER TABLE properties DROP COLUMN latitude')
        c.execute('ALTER TABLE properties DROP COLUMN longitude')
        c.execute('ALTER TABLE properties DROP COLUMN owner_name')
        c.execute('DROP TABLE property_images')
    main.init_db()
    main.init_db()
    old=client.get('/api/properties').json()
    assert len(old)==8 and old[0]['title']=='The Courtyard Residence'
    assert old[0]['latitude'] is None and old[0]['image_url'] is None
    assert upload(client,listing()).status_code==201
