#!/usr/bin/env python3
"""Privately configure Gmail SMTP for the installed sandbox service."""
import getpass
import os
from pathlib import Path
import re
import smtplib
import ssl
import tempfile


def main():
    path=Path.home()/'.config/bhoomi-sandbox/environment'
    content=path.read_text()
    email=input('Gmail sending address: ').strip()
    if not re.fullmatch(r'[A-Za-z0-9._+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}',email):
        raise SystemExit('Enter a valid Gmail or Google Workspace email address.')
    password=getpass.getpass('Google app password (hidden): ').replace(' ','')
    if not re.fullmatch(r'[A-Za-z0-9]{16}',password):
        raise SystemExit('Use a 16-character Google app password, not your regular password.')
    # Verify credentials without sending email or exposing SMTP protocol logs.
    try:
        with smtplib.SMTP('smtp.gmail.com',587,timeout=20) as smtp:
            smtp.starttls(context=ssl.create_default_context());smtp.login(email,password)
    except Exception:
        raise SystemExit('Gmail authentication failed. Configuration was not changed.') from None
    settings={'SMTP_HOST':'smtp.gmail.com','SMTP_PORT':'587','SMTP_SSL':'false','SMTP_FROM':email,'SMTP_USERNAME':email,'SMTP_PASSWORD':password}
    lines=[line for line in content.splitlines() if line.split('=',1)[0] not in settings]
    lines.extend(f'{key}={value}' for key,value in settings.items())
    fd,temp=tempfile.mkstemp(dir=path.parent,prefix='.gmail-')
    try:
        with os.fdopen(fd,'w') as out:out.write('\n'.join(lines)+'\n')
        os.chmod(temp,0o600);os.replace(temp,path)
    finally:
        if os.path.exists(temp):os.unlink(temp)
    print('Gmail credentials verified and saved privately. Restart with: systemctl --user restart bhoomi-sandbox.service')


if __name__=='__main__':main()
