"""Small, read-only cache. No user-entered strings or exact amounts leave this projection."""
from collections import Counter
from datetime import date,datetime,timedelta
from zoneinfo import ZoneInfo
import preferences as pref
from pathlib import Path
import sqlite3,json,sys
import daily,dashboard,organizer

ZONE=ZoneInfo(pref.TIMEZONE)
def summary(db,now=None):
    now=(now or datetime.now(ZONE)).astimezone(ZONE)
    today=now.date()
    mode,hold=organizer.settings(db)
    agenda=organizer.agenda(db,today)
    tasks=db.execute("SELECT * FROM tasks WHERE first_due!=''").fetchall()
    dates={}
    for i in range(8):
        day=today+timedelta(days=i)
        d=day.isoformat()
        due=Counter(k for when,k,_ in agenda if when==d and k in
            ('bills','claims','applications','inbox','sessions','documents','assets','gear','batches','funds','flows'))
        # Later dates count scheduled occurrences only, not predicted completions.
        for t in tasks:
            if organizer.paused(mode,t['area'],t['priority']) or (t['snooze'] or '')>d:continue
            scheduled=dashboard.window(t,day)
            if (scheduled==day or t['snooze']==d or i==0 and scheduled<=day) and not dashboard.checked(db,t,scheduled):
                due['cleaning']+=1
        dates[d]=dict(due)
    diary={}
    for day in (today-timedelta(days=1),today):
        d=str(day)
        r=db.execute('select * from daily where date=?',(d,)).fetchone()
        def flag(key,goal):
            return 'unknown' if not r or r[key] is None or not goal else ('met' if r[key]>=goal else 'below')
        diary[d]={'steps':flag('steps',pref.STEPS),'water':flag('water_ml',daily.goal(db,d)),
                  'diary_finished':bool(r and r['nutrition_status']=='Complete')}
    return {'schema':1,'as_of':now.isoformat(timespec='minutes'),'expires':datetime.fromtimestamp(now.timestamp()+30*3600,ZONE).isoformat(timespec='minutes'),
            'pantry_paused':hold,'prepared_servings':int(db.execute('select coalesce(sum(fridge+freezer),0) from prepared').fetchone()[0]),
            'open_claims':db.execute("select count(*) from claims where stage not in ('Deposited','Reconciled')").fetchone()[0],
            'due_counts':dates,'goals_as_logged':diary}

if __name__=='__main__':
    with sqlite3.connect(Path('household.sqlite3').resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN')
        print(json.dumps(summary(db),separators=(',',':')))
