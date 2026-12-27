"""Build a private standalone installation beside, never inside, the source tree."""
import argparse
from datetime import date, timedelta
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
CODE = """bridge.py briefing.py daily.py dashboard.py finance.py home.css household.py intake.py
kitchen.py ledger.js ledger.py meals.py monthly.html organizer.py phone.py planning.py record_review.py reviewbox.py
reviews.py routines.py safeguards.py spending.js spending.py supplies.py toronto_weather.py vitals.py
water.js weighins.py verify_restore.py migrations.py preferences.py setup_household.py test_household.py test_links.py""".split()
LAUNCHERS = ['Start.command','Phone.command','Import Health.command','Encrypted-Backup.command']


def initial_files(folder, mode='blank', timezone='America/Toronto', weather=False):
    ZoneInfo(timezone)
    options = dict(primary='Chequing', timezone=timezone, toronto_weather=weather, steps=None,
                   water_ml=None, pay_dates=[], menu=[], periods={}, demo=mode=='demo')
    foods, lines = {}, []
    if mode in ('demo','test'):
        for key in ('rice','oats','lentils','peas'):
            foods[key] = dict(name=key.title(), unit='g', location='Pantry', pack=1000,
                              estimated_pack=False, weekly_use=350, label=None, sku=key)
            options['menu'].append(['Example',key.title()+' sample',key,{},['Sample quantities only.']])
        lines = [dict(id='rice',packs=1,line_cents=500)]
        options.update(steps=10000,water_ml=3000)
    if mode=='test':
        options.update(old_batch='fixture',linked_claim='Sample refund',pay_name='Example payroll',
            pay_dates=[f'2027-{m:02}-28' for m in range(1,8)],
            periods={f'2027-{m:02}':[400000,50000,10000,100000 if m==3 else 0] for m in range(1,4)},
            toronto_weather=True)
    schedule=[]
    for title,at,end,step in [
        ('Daily check-in','19:35','19:45','Review food, water, activity and any weight measured. Leave missing values blank.'),
        ('Weekly review','18:00','18:25','Check bills, training, stock and meals for the next week.'),
        ('Month close','19:35','20:10','Reconcile statements before marking the month complete.'),
        ('Quarterly review','19:30','20:10','Review subscriptions, maintenance and restore a backup in isolation.'),
        ('Annual review','14:00','15:00','Check next year’s dates and review the previous year.'),
        ('Payday review','17:30','17:50','Confirm actual deposits before allocating cash.')]:
        schedule.append(dict(name=title,date='2000-01-01',start=at,end=end,steps=['1. '+step],dates=options['pay_dates']))
    for name,obj in [('household_config',options),('cleaning',[]),('review_schedule',schedule),
                     ('nutrition',dict(schema=1,foods=foods)),('inventory',dict(schema=1,events=[])),
                     ('cart',dict(id='first-cart',status='estimate',currency='CAD',store='',lines=lines))]:
        with (folder/(name+'.json')).open('x',encoding='utf-8') as stream:
            json.dump(obj,stream,ensure_ascii=False,indent=2)
            stream.write('\n')
    (folder/'.gitignore').write_text('*\n')


def demo_records():
    import household as app
    from contextlib import closing
    from math import sin
    today=date.today()
    with closing(app.connect()) as db:
        if not app.pref.CONFIG.get('demo') or db.execute('SELECT 1 FROM daily').fetchone():
            raise ValueError('Demo requires a new demo installation.')
        with db:
            def add(k,**fields):
                app.update(db,dict(page=k,**{key:str(v) for key,v in fields.items()}),'Fictional demo')
            for n in range(89,-1,-1):
                d=today-timedelta(days=n)
                if n%13==3:continue
                r=dict(steps=6000+97*n%6500,water_ml=2000+250*(n%6),sleep_hours=round(7+sin(n)/2,1),
                       kcal=2100+50*(n%9),nutrition_status='Complete' if n else 'In progress',protein_g=110+n%17)
                if n%9: r['weight_kg']=round(75+sin(n/4)*.5+n/80,2)
                add('daily',date=d,**r)
                if n%3==0:add('training',activity='Walk',date=d,minutes=25+n%30,entry_type='Completed')
                if n%7==0:add('transactions',date=d,category='Groceries',description='Example market',account='Chequing',cents=55+n%21)
            add('accounts',account='Chequing',date=today,kind='Chequing',cents=1650,basis='Confirmed',floor_cents=350)
            for n,total in [(4,95),(12,450),(26,800)]:
                add('flows',name='Example bill '+str(n),account='Chequing',date=today+timedelta(days=n),kind='Payment',status='Planned',cents=total)
            add('flows',name='Unconfirmed pay',account='Chequing',date=today+timedelta(days=7),kind='Income',status='Planned',cents=1500)
            add('tasks',task='Example laundry',first_due=today,every_days=7)
            add('sessions',date=today+timedelta(days=1),activity='Ride',session='Easy',duration_minutes=45)
        app.safeguards.committed()


def install(destination, demo=False, timezone='America/Toronto', weather=False):
    dest=Path(destination).expanduser().resolve()
    if dest==ROOT or ROOT in dest.parents or any((p/'.git').exists() for p in (dest,*dest.parents)):
        raise ValueError('Choose a private destination outside source control.')
    if dest.exists():
        raise FileExistsError('Destination already exists. Choose a new directory.')
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as staging:
        target=Path(staging)/'installation'
        target.mkdir(mode=0o700)
        for name in CODE+LAUNCHERS:
            shutil.copy2(ROOT/name,target/name)
        initial_files(target,'demo' if demo else 'blank',timezone,weather)
        if demo:
            subprocess.run([sys.executable,'-c','import setup_household as s; s.demo_records()'],cwd=target,check=True,env={**os.environ,'TZ':timezone})
        subprocess.run([sys.executable,'household.py','--snapshot'],cwd=target,check=True)
        if dest.exists():raise FileExistsError(dest)
        target.rename(dest)
    return dest


if __name__=='__main__':
    os.umask(0o077)
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('destination')
    args.add_argument('--demo',action='store_true')
    args.add_argument('--timezone',default='America/Toronto')
    args.add_argument('--toronto-weather',action='store_true')
    opts=args.parse_args()
    print('Installed in',install(opts.destination,opts.demo,opts.timezone,opts.toronto_weather))
