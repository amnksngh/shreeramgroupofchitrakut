#!/usr/bin/env python3
"""Consistent SQLite snapshot including uploaded photos, written to a new path."""
import argparse
import os
from pathlib import Path
import sqlite3


def backup(source, destination):
    source=Path(source).resolve()
    destination=Path(destination).resolve()
    if source==destination:
        raise ValueError('Backup destination must differ from the live database')
    # Reserve the filename first so old backups are never overwritten.
    fd=os.open(destination,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    os.close(fd)
    try:
        with sqlite3.connect(source.as_uri()+'?mode=ro',uri=True) as src:
            with sqlite3.connect(destination) as dst:
                src.backup(dst)
                if dst.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                    raise RuntimeError('Backup integrity check failed')
    except Exception:
        destination.unlink()  # Only the incomplete file created by this invocation.
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination')
    parser.add_argument('--source',default=os.getenv('DATABASE_PATH','/data/bhoomi.db'))
    args=parser.parse_args()
    backup(args.source,args.destination)
    print('Backup completed and integrity checked. Store a copy off this server.')
