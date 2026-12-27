"""Prepare changes offline, verify them and commit through the ordinary household editor."""
from datetime import datetime,date,timedelta
from pathlib import Path
from contextlib import closing
import argparse,os,json,sqlite3,subprocess,sys,shlex,shutil
import household as app, briefing, vitals, safeguards, finance

def health_backup():
    if sys.platform=='darwin':
        check=subprocess.run(['/usr/sbin/lsof','-n','-t','household.sqlite3'],capture_output=True,text=True)
        app.check(check.returncode==0 and not check.stderr and set(check.stdout.split())=={str(os.getpid())},
                  'Close the running Household server with Control-C first, then reopen Import Health.command.')
    dest=Path('.backups')/datetime.now().strftime('%Y%m%d-%H%M%S-%f-health')
    shutil.copytree('.',dest,ignore=shutil.ignore_patterns('.backups','.connections','__pycache__','household-manager','.git'))
    with closing(sqlite3.connect((dest/'household.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)) as backup:
        app.check(backup.execute('pragma integrity_check').fetchone()[0]=='ok','Check the health backup.')
    print('Local backup',dest)

def review_health(db,opts):
    last=date.fromisoformat(opts.end) if opts.end else datetime.now(briefing.ZONE).date()-timedelta(days=1)
    first=date.fromisoformat(opts.start) if opts.start else last-timedelta(days=29)
    data,sessions=vitals.read(opts.health,first,last,opts.source)
    changes,warnings=vitals.changes(db,data,sessions)
    print('Health ·',first,'to',last)
    for warning in warnings:print(warning)
    for caption,_ in changes:print(caption)
    if not changes:print('No new records.');return False
    if not opts.apply and not (opts.interactive and input('Save these records? Type SAVE to continue: ').strip()=='SAVE'):
        print('Preview only.');return False
    health_backup()
    with db:
        db.execute('BEGIN IMMEDIATE')
        app.check(changes==vitals.changes(db,data,sessions)[0],'Records changed. Preview again.')
        for _,entry in changes:app.update(db,entry,'Health import')
    return True

def import_rows(db,rows):
    app.check(isinstance(rows,list) and len(rows)<=100,'Supply up to 100 evidence rows.')
    before=db.execute('select count(*) from evidence').fetchone()[0]
    with db:app.update(db,{'page':'evidence','action':'stage','records':json.dumps(rows)},'Local intake')
    print('New evidence',db.execute('select count(*) from evidence').fetchone()[0]-before)
    for row in rows:
        r=db.execute('select kind,result from evidence where ref=?',(row['ref'],)).fetchone()
        app.check(r is not None,'Source missing after import.')
        print(*r)
    return True

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    g=parser.add_mutually_exclusive_group(required=True)
    g.add_argument('--health');g.add_argument('--intake');g.add_argument('--interactive',action='store_true')
    g.add_argument('--refresh',action='store_true')
    parser.add_argument('--start');parser.add_argument('--end');parser.add_argument('--source',default='')
    parser.add_argument('--apply',action='store_true')
    opts=parser.parse_args()
    if opts.interactive:
        paths=shlex.split(input('Drag an Apple Health ZIP, XML or Garmin CSV here, then press Return: '))
        app.check(len(paths)==1,'Choose one file.')
        opts.health=paths[0]
        opts.source=input('Apple Health source name, if needed. Return to detect conflicts: ').strip()
    app.check(Path('household.sqlite3').is_file(),'Use the installed project.')
    with closing(app.connect()) as db:
        if opts.health:
            if not review_health(db,opts):return
        elif opts.intake:
            rows=json.loads(sys.stdin.read() if opts.intake=='-' else Path(opts.intake).read_text())
            import_rows(db,rows)
        safeguards.committed()
        app.snapshot(db)
        print('Saved and verified. Refresh the dashboard.')
if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,sqlite3.Error,OSError) as exc:sys.exit('Check the import before retrying. '+str(exc))
