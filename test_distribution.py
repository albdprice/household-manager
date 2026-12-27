"""Exercise only installations generated in a new temporary directory."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile

from setup_household import install
from verify_restore import verify
from check_release import compare_install


def run(folder, *args, ok=True):
    result = subprocess.run([sys.executable, *args], cwd=folder, capture_output=True, text=True)
    assert (result.returncode == 0) == ok, result.stderr
    return result


def test():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        blank = install(root/'First home')
        demo = install(root/'Sample', demo=True)
        for dest in (blank, demo):
            assert (dest/'Household.html').is_file() and (dest/'Finance.html').is_file()
            run(dest, '-c', 'import household as h; db=h.connect(); [h.page(db,dict(page=k)) for k in h.titles]; db.close()')
        assert not compare_install(blank) and not compare_install(demo)
        source = blank/'daily.py'
        original = source.read_bytes()
        source.write_bytes(original+b'\n# A local edit\n')
        assert compare_install(blank) == ['Content differs — daily.py']
        source.unlink()
        assert compare_install(blank) == ['Missing or redirected file — daily.py']
        source.symlink_to(blank/'household_config.json')
        assert compare_install(blank) == ['Missing or redirected file — daily.py']
        source.unlink()
        source.write_bytes(original)
        assert not compare_install(blank)
        assert 'Fictional demonstration' in (demo/'Household.html').read_text()
        for dest in (blank, Path(__file__).parent/'unsafe-installation'):
            try:
                install(dest)
            except (FileExistsError, ValueError):
                pass
            else:
                raise AssertionError('An unsafe destination was accepted.')
        assert json.loads((blank/'household_config.json').read_text())['steps'] is None
        with closing(sqlite3.connect(blank/'household.sqlite3')) as db:
            for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='sqlite_sequence'"):
                assert db.execute('SELECT count(*) FROM '+name).fetchone()[0] == int(name=='settings'), name
            db.execute('DROP INDEX flow_calendar')
            db.execute('DROP INDEX activity_day')
            db.execute('PRAGMA user_version=1')
            db.commit()
        for _ in range(2):
            run(blank, 'household.py', '--snapshot')
        copies = list((blank/'.backups').glob('before-v1-to-v2-*'))
        assert len(copies) == 1
        with closing(sqlite3.connect(copies[0])) as db:
            assert db.execute('PRAGMA user_version').fetchone() == (1,)
        with closing(sqlite3.connect(blank/'household.sqlite3')) as db:
            assert db.execute('PRAGMA user_version').fetchone() == (2,)
            db.execute('PRAGMA user_version=99')
            db.commit()
        before = (blank/'household.sqlite3').read_bytes()
        assert 'newer application' in run(blank, 'household.py', '--snapshot', ok=False).stderr
        assert before == (blank/'household.sqlite3').read_bytes()
        run(demo, '-c', 'import household as h; db=h.connect(); h.safeguards.rotation(db,h.date.today()+h.timedelta(days=8)); db.close()')
        backup = sorted((demo/'.backups').glob('week-*.tgz'))[-1]
        counts = verify(backup)
        assert 75 <= counts['daily'] < 90 and counts['transactions'] and counts['training']
        with tarfile.open(backup) as tar:
            for name in ('inventory.json','cart.json','nutrition.json','household_config.json'):
                assert tar.extractfile(name).read() == (demo/name).read_bytes()
        print('Passed blank and demo setup, all pages, migration, repeat run, newer-version refusal and isolated recovery.')


if __name__ == '__main__':
    test()
