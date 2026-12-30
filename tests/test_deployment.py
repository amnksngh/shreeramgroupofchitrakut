import importlib.util
from pathlib import Path
import sqlite3
import stat

import pytest
from fastapi.testclient import TestClient
from app import main


def script(name):
    path=Path(__file__).resolve().parents[1]/'scripts'/name
    spec=importlib.util.spec_from_file_location(name.replace('-','_'),path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def configure(monkeypatch,tmp_path):
    monkeypatch.setattr(main,'APP_ENV','sandbox')
    monkeypatch.setattr(main,'DEMO',False)
    monkeypatch.setattr(main,'SECURE',True)
    monkeypatch.setattr(main,'DB_PATH',str(tmp_path/'sandbox.db'))
    monkeypatch.setenv('APP_ORIGIN','https://shreeramgroupofchitrakut.com')
    monkeypatch.setenv('BOOTSTRAP_EMAIL','owner@example.test')
    monkeypatch.setenv('BOOTSTRAP_PASSWORD','TestOnly-UniquePassword12345')


def test_public_sandbox_bootstraps_private_owner_and_secure_session(monkeypatch,tmp_path):
    configure(monkeypatch,tmp_path)
    with TestClient(main.app,base_url='https://shreeramgroupofchitrakut.com') as c:
        r=c.get('/api/config')
        assert r.json()=={'demo':False,'environment':'sandbox'}
        assert r.headers['x-robots-tag']=='noindex, nofollow, noarchive'
        assert r.headers['cache-control']=='no-store'
        r=c.post('/api/auth/login',json={'email':'owner@example.test','password':'TestOnly-UniquePassword12345'},headers={'Origin':'https://shreeramgroupofchitrakut.com'})
        assert r.status_code==200,r.text
        assert 'Secure' in r.headers['set-cookie']
        assert c.get('/api/properties').json()==[]
        assert c.post('/api/users',json={'name':'Test User','email':'tester@example.test','password':'BhoomiDemo2026!','roles':['sales person']}).status_code==422
        assert c.post('/api/auth/logout',headers={'Origin':'https://unrelated.example'}).status_code==403
        assert c.post('/api/auth/login',json={'email':'admin@bhoomi.demo','password':'BhoomiDemo2026!'}).status_code==401


def test_public_startup_rejects_demo_mode_and_insecure_origin(monkeypatch,tmp_path):
    configure(monkeypatch,tmp_path)
    monkeypatch.setattr(main,'DEMO',True)
    with pytest.raises(RuntimeError,match='shared demo'): main.init_db()
    monkeypatch.setattr(main,'DEMO',False)
    monkeypatch.setattr(main,'SECURE',False)
    with pytest.raises(RuntimeError,match='secure cookies'): main.init_db()
    monkeypatch.setattr(main,'SECURE',True)
    monkeypatch.setenv('APP_ORIGIN','http://shreeramgroupofchitrakut.com')
    with pytest.raises(RuntimeError,match='HTTPS'): main.init_db()


def test_copying_local_demo_database_cannot_publish_known_passwords(monkeypatch,tmp_path):
    configure(monkeypatch,tmp_path)
    monkeypatch.setattr(main,'APP_ENV','local')
    monkeypatch.setattr(main,'DEMO',True)
    main.init_db()
    monkeypatch.setattr(main,'APP_ENV','sandbox')
    monkeypatch.setattr(main,'DEMO',False)
    with pytest.raises(RuntimeError,match='database contains shared demo'): main.init_db()


def test_environment_files_private_distinct_and_never_overwritten(tmp_path):
    prepare=script('prepare-deployment.py').prepare
    token='exampleTestTokenForTestingOnly1234567890'
    sandbox=prepare('sandbox','owner@example.test',token,'cloudflare/cloudflared:latest',tmp_path)
    production=prepare('production','owner@example.test',token,'cloudflare/cloudflared:latest',tmp_path)
    assert stat.S_IMODE(sandbox.stat().st_mode)==0o600
    def password(p): return next(x for x in p.read_text().splitlines() if x.startswith('BOOTSTRAP_PASSWORD='))
    assert password(sandbox)!=password(production)
    before=sandbox.read_text()
    with pytest.raises(FileExistsError): prepare('sandbox','owner@example.test',token,'cloudflare/cloudflared:latest',tmp_path)
    assert sandbox.read_text()==before
    with pytest.raises(ValueError): prepare('sandbox','owner@example.test','bad token','cloudflare/cloudflared:latest',tmp_path)


def test_consistent_backup_includes_images_and_preserves_existing_backups(tmp_path):
    backup=script('backup-database.py').backup
    src=tmp_path/'live.db';dest=tmp_path/'snapshot.db'
    with sqlite3.connect(src) as c:
        c.execute('CREATE TABLE images(id INTEGER PRIMARY KEY,data BLOB)')
        c.execute('INSERT INTO images VALUES(1,?)',(b'photo-test-bytes',))
    backup(src,dest)
    with sqlite3.connect(dest) as c:
        assert c.execute('SELECT data FROM images').fetchone()[0]==b'photo-test-bytes'
    assert stat.S_IMODE(dest.stat().st_mode)==0o600
    with pytest.raises(FileExistsError): backup(src,dest)
    with pytest.raises(ValueError): backup(src,src)


def test_public_http_redirects_to_configured_domain(monkeypatch,tmp_path):
    configure(monkeypatch,tmp_path)
    with TestClient(main.app,base_url='http://127.0.0.1:8010',follow_redirects=False) as c:
        r=c.get('/?view=properties')
        assert r.status_code==307
        assert r.headers['location']=='https://shreeramgroupofchitrakut.com/?view=properties'
        assert c.get('/health').status_code==200
