"""Local rotation by calendar period. No outbound connections."""
from pathlib import Path
from datetime import datetime, date, timedelta
import json, sqlite3, tarfile, tempfile, zipfile, os, contextlib, secrets
import finance

ROOT=Path('.backups')
FILES=('inventory.json','nutrition.json')

def init(db):
    db.execute('''CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY, stamp TEXT, source TEXT,
        subject TEXT, details TEXT, tag TEXT UNIQUE, undone INTEGER DEFAULT 0)''')
    ROOT.mkdir(mode=0o700,exist_ok=True)
    pending=ROOT/'pending.json'
    if pending.exists():
        data=json.loads(pending.read_text())
        if not db.execute('SELECT 1 FROM journal WHERE tag=?',(data['tag'],)).fetchone():
            restore(data['files'])
        pending.unlink()

def atomic(path,data):
    path=Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
    os.replace(f.name,path)

def restore(files):
    for name,body in files.items():
        if name in FILES:atomic(name,body.encode())

def rotation(db,now=None):
    if db.in_transaction:return
    now=now or date.today()
    daily=ROOT/f'day-{now}.sqlite3'
    weekly=ROOT/now.strftime('week-%G-%V.tgz')
    month=ROOT/now.strftime('finance-%Y-%m.zip')
    if all(f.is_file() for f in (daily,weekly,month)):return
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        copy=Path(folder)/'household.sqlite3'
        dest=sqlite3.connect(copy)
        try:
            db.backup(dest)
            if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                raise ValueError('Backup failed integrity check. Keep earlier copies.')
        finally:dest.close()
        if not weekly.exists():
            bundle=Path(folder)/weekly.name
            with tarfile.open(bundle,'w:gz') as tar:
                tar.add(copy,'household.sqlite3')
                for f in sorted(Path('.').iterdir()):
                    if f.name=='household-manager' or f.name.startswith('.') or f.name.startswith('household.sqlite3') or f.name=='__pycache__':continue
                    tar.add(f)
            with tarfile.open(bundle) as tar:
                for f in [copy.name,*FILES]:tar.getmember(f)
            bundle.replace(weekly)
        if not month.exists():
            bundle=Path(folder)/month.name
            with zipfile.ZipFile(bundle,'w',zipfile.ZIP_DEFLATED) as z:
                for year in {now.year,(now.replace(day=1)-timedelta(days=1)).year}:
                    z.writestr(f'Finance-{year}.xlsx',finance.export(db,year))
                tables=['transactions','balances','budgets','debts','recurring','bills','accounts','flows','funds','claims']
                z.writestr('ledgers.json',json.dumps({t:[dict(r) for r in db.execute('SELECT * FROM '+t)] for t in tables}))
            with zipfile.ZipFile(bundle) as z:
                if z.testzip():raise ValueError('Monthly archive damaged')
            bundle.replace(month)
        if not daily.exists():copy.replace(daily)

def state(db):
    tables=db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT IN ('journal','bank_history','imports')")
    return {(t,i):list(r) for t, in tables if t.isidentifier() for i,*r in db.execute(f'SELECT rowid,* FROM "{t}"')}

def undo(db,number):
    row=db.execute('SELECT id,details FROM journal WHERE undone=0 ORDER BY id DESC LIMIT 1').fetchone()
    if not row or int(number)!=row[0]:raise ValueError('Refresh history before undoing.')
    info=json.loads(row[1])
    current=state(db)
    for t,i,a,b in info['rows']:
        if current.get((t,i))!=b:raise ValueError('Records changed since save. Review manually.')
    for name,(a,b) in info['files'].items():
        if Path(name).read_text()!=b:raise ValueError('Stock changed since save. Review manually.')
    for t,i,a,b in info['rows']:
        if b is not None:db.execute(f'DELETE FROM "{t}" WHERE rowid=?',(i,))
    for t,i,a,b in info['rows']:
        if a is not None:
            cols=[r[1] for r in db.execute(f'pragma table_info("{t}")')][:len(a)]
            db.execute(f'INSERT INTO "{t}" (rowid,{",".join(cols)}) VALUES (?'+',?'*len(a)+')',(i,*a))
    restore({name:pair[0] for name,pair in info['files'].items()})
    db.execute('UPDATE journal SET undone=1 WHERE id=?',(number,))

@contextlib.contextmanager
def track(db,subject,source='Project'):
    rotation(db)
    if not db.in_transaction:db.execute('BEGIN IMMEDIATE')
    db.execute('SAVEPOINT household_change')
    before=state(db)
    files={k:Path(k).read_text() for k in FILES}
    tag=secrets.token_hex(12)
    pending=ROOT/'pending.json'
    try:
        if subject.split()[0] in ('kitchen','products','stock','batches','backups','receipts'):
            atomic(pending,json.dumps(dict(files=files,tag=tag)).encode())
        yield
        after=state(db)
        diff=[(t,i,before.get((t,i)),after.get((t,i))) for t,i in sorted(set(before)|set(after)) if before.get((t,i))!=after.get((t,i))]
        changed={k:(v,Path(k).read_text()) for k,v in files.items() if v!=Path(k).read_text()}
        if diff or changed:
            db.execute('INSERT INTO journal(stamp,source,subject,details,tag,undone) VALUES(?,?,?,?,?,?)',
                (datetime.now().astimezone().isoformat(timespec='seconds'),source,subject,json.dumps(dict(rows=diff,files=changed)),tag,int(subject=='backups undo')))
        db.execute('RELEASE household_change')
    except BaseException:
        db.execute('ROLLBACK TO household_change')
        db.execute('RELEASE household_change')
        restore({k:v for k,v in files.items() if Path(k).read_text()!=v})
        raise

def committed():
    (ROOT/'pending.json').unlink(missing_ok=True)
