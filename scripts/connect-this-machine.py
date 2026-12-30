#!/usr/bin/env python3
"""Finish the named Cloudflare tunnel after the user authorizes this machine."""
import json
import os
from pathlib import Path
import subprocess
import uuid

BIN=Path('/home/amnksngh/.local/bin/cloudflared')
CONFIG=Path('/home/amnksngh/.config/bhoomi-sandbox')
CERT=Path('/home/amnksngh/.cloudflared/cert.pem')
DOMAIN='shreeramgroupofchitrakut.com'
NAME='bhoomi-chitrakut-sandbox'


def run(*args):
    result=subprocess.run([str(BIN),*args],capture_output=True,text=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or 'Cloudflare command failed')
    return result.stdout


def connect():
    if not CERT.exists():
        raise SystemExit('Cloudflare authorization is still required. Complete cloudflared tunnel login first.')
    CONFIG.mkdir(mode=0o700,parents=True,exist_ok=True)
    identity=CONFIG/'tunnel-id'
    if identity.exists():
        tunnel_id=str(uuid.UUID(identity.read_text().strip()))
    else:
        tunnels=json.loads(run('tunnel','list','--output','json')) or []
        if any(t['name']==NAME for t in tunnels):
            raise SystemExit('A tunnel with this name already exists. Inspect ownership before reusing it; no changes made.')
        run('tunnel','create',NAME)
        tunnels=json.loads(run('tunnel','list','--output','json')) or []
        matching=[t for t in tunnels if t['name']==NAME]
        if len(matching)!=1:
            raise SystemExit('Tunnel creation needs inspection; could not resolve a unique ID.')
        tunnel_id=str(uuid.UUID(matching[0]['id']))
        fd=os.open(identity,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'w') as f: f.write(tunnel_id+'\n')
    credentials=Path('/home/amnksngh/.cloudflared')/(tunnel_id+'.json')
    if not credentials.exists():
        raise SystemExit('The named tunnel credential file is missing; no DNS changes made.')
    credentials.chmod(0o600)
    config=CONFIG/'tunnel.yml'
    body=(f'tunnel: {tunnel_id}\ncredentials-file: {credentials}\ningress:\n'
          f'  - hostname: {DOMAIN}\n    service: http://127.0.0.1:8010\n'
          '  - service: http_status:404\n')
    if config.exists() and config.read_text()!=body:
        raise SystemExit('Existing tunnel configuration differs; inspect before replacing.')
    config.write_text(body);config.chmod(0o600)
    run('tunnel','--config',str(config),'ingress','validate')
    # Never overwrite an existing unrelated DNS record.
    route_result=run('tunnel','route','dns',tunnel_id,DOMAIN)
    unit=Path('/home/amnksngh/.config/systemd/user/bhoomi-tunnel.service')
    service=f'''[Unit]
Description=Cloudflare Tunnel for Bhoomi temporary sandbox
After=network-online.target bhoomi-sandbox.service
Requires=bhoomi-sandbox.service

[Service]
Type=simple
ExecStart={BIN} tunnel --no-autoupdate --config {config} run
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true

[Install]
WantedBy=default.target
'''
    if unit.exists() and unit.read_text()!=service:
        raise SystemExit('Existing tunnel service differs; inspect before replacing.')
    unit.write_text(service)
    subprocess.run(['systemctl','--user','daemon-reload'],check=True)
    subprocess.run(['systemctl','--user','enable','--now','bhoomi-tunnel.service'],check=True)
    print('Tunnel service started. Check public HTTPS, DNS propagation, and the login before declaring the site live.')
    print('Public URL: https://'+DOMAIN)


if __name__=='__main__':
    connect()
