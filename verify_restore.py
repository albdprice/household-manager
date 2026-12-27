"""Check a trusted local weekly snapshot in an isolated temporary directory."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import tarfile
import tempfile


def verify(archive):
    required = ('household.sqlite3', 'nutrition.json', 'inventory.json', 'cart.json',
                'household_config.json', 'review_schedule.json')
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        with tarfile.open(archive, 'r:gz') as bundle:
            for name in required:
                matches = [m for m in bundle.getmembers() if m.name == name]
                if len(matches) != 1 or not matches[0].isfile():
                    raise ValueError('Missing, repeated or invalid component ' + name)
                with bundle.extractfile(matches[0]) as src, (folder/name).open('xb') as dest:
                    shutil.copyfileobj(src, dest)
        def read(name):
            return json.loads((folder/name).read_text(encoding='utf8'))
        if not (isinstance(read('inventory.json')['events'], list) and
                isinstance(read('nutrition.json')['foods'], dict) and
                isinstance(read('cart.json')['lines'], list) and
                isinstance(read('household_config.json'), dict) and
                isinstance(read('review_schedule.json'), list)):
            raise ValueError('Invalid JSON structure in the backup.')
        with closing(sqlite3.connect((folder/required[0]).as_uri()+'?mode=ro', uri=True)) as db:
            if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or db.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('Restored database failed its consistency check.')
            counts = {name: db.execute('SELECT count(*) FROM '+name).fetchone()[0]
                      for name in ('daily', 'transactions', 'training', 'settings')}
            return counts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive')
    verify(parser.parse_args().archive)
    print('Restore check passed. Temporary copy removed.')
