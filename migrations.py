"""Ordered upgrades. Version 1 is the original daily/recipe schema."""
from pathlib import Path
import sqlite3
from datetime import datetime
from contextlib import closing

VERSION = 2


def prepare(db):
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if not 0 <= version <= VERSION:
        raise ValueError('This household needs a newer application version. No upgrade was attempted.')
    if version < VERSION and db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
        root = Path('.backups')
        root.mkdir(mode=0o700, exist_ok=True)
        path = root / datetime.now().strftime(f'before-v{version}-to-v{VERSION}-%Y%m%d-%H%M%S-%f.sqlite3')
        path.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(path)) as copy:
            db.backup(copy)
            if copy.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Pre-upgrade database copy failed verification.')
    db.execute('BEGIN IMMEDIATE')


def finish(db):
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version == 1:
        db.execute('CREATE INDEX IF NOT EXISTS flow_calendar ON flows(date,status,account)')
        db.execute('CREATE INDEX IF NOT EXISTS activity_day ON training(date,entry_type)')
        db.execute('PRAGMA user_version=2')
        if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('Database upgrade failed its consistency check.')
    if db.execute('PRAGMA user_version').fetchone()[0] != VERSION:
        raise ValueError('Incomplete database migration.')
