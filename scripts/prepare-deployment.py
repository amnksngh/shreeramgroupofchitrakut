#!/usr/bin/env python3
"""Create private per-environment deployment credentials on the target server."""
import argparse
import getpass
import os
from pathlib import Path
import re
import secrets


def prepare(environment, email, token, image, directory):
    if environment not in {'sandbox', 'production'}:
        raise ValueError('Choose sandbox or production')
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email) or any(x in email for x in "'\"$\\"):
        raise ValueError('Enter a valid owner login email')
    if not re.fullmatch(r'[A-Za-z0-9_+/=-]{20,}',token):
        raise ValueError('Paste only the tunnel token, not the Docker command')
    if not re.fullmatch(r'cloudflare/cloudflared(?::[A-Za-z0-9_.-]+|@sha256:[a-f0-9]{64})',image):
        raise ValueError('Use a cloudflare/cloudflared image tag or digest')
    path=Path(directory)/f'.env.{environment}'
    password=secrets.token_urlsafe(32)
    content=(f'APP_ENV={environment}\nAPP_ORIGIN=https://shreeramgroupofchitrakut.com\n'
             f'BOOTSTRAP_EMAIL={email}\nBOOTSTRAP_PASSWORD={password}\n'
             f'CLOUDFLARE_TUNNEL_TOKEN={token}\nCLOUDFLARED_IMAGE={image}\n')
    # Exclusive creation: never rotate an existing installation accidentally.
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,'w') as out:
        out.write(content)
    return path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('environment',choices=['sandbox','production'])
    parser.add_argument('--owner-email',required=True)
    parser.add_argument('--cloudflared-image',required=True)
    args=parser.parse_args()
    token=getpass.getpass('Dedicated Cloudflare tunnel token (hidden): ').strip()
    try:
        path=prepare(args.environment,args.owner_email,token,args.cloudflared_image,Path(__file__).resolve().parent.parent)
    except (ValueError,FileExistsError) as exc:
        parser.error(str(exc))
    print(f'Created {path.name} with mode 0600. No credentials were printed.')
    print('Save the BOOTSTRAP_PASSWORD from this private file in your password manager.')
    print('The password initializes a NEW database only; this file does not reset existing accounts.')


if __name__=='__main__':
    main()
