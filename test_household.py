"""Run on an isolated copy using HTTP requests in memory."""
import shutil, tempfile, subprocess, sys, os
from pathlib import Path
if __name__=='__main__' and '--isolated' not in sys.argv:
    with tempfile.TemporaryDirectory() as d:
        from setup_household import CODE, initial_files
        for name in CODE:
            shutil.copy(Path(__file__).with_name(name),d)
        initial_files(Path(d),'test')
        Path(d,'.isolated').touch()
        subprocess.run([sys.executable,'test_household.py','--isolated'],cwd=d,check=True)
    sys.exit()
if __name__=='__main__':
    if not Path('.isolated').is_file() or Path('household.sqlite3').exists():sys.exit('Run the test suite without --isolated.')
    import household as app
    from io import BytesIO
    from types import SimpleNamespace
    from urllib.parse import urlencode
    from zipfile import ZipFile
    db=app.connect()
    class Mock(app.Handler):
        def setup(self): self.rfile=BytesIO(self.request);self.wfile=BytesIO()
        def log_message(self,*args):pass
        def finish(self):self.result=self.wfile.getvalue()
    def request(path='/',expected=200,_db=None,**p):
        data=urlencode(dict(token=app.TOKEN,**p)).encode() if p else b''
        raw=(('POST' if p else 'GET')+' '+path+' HTTP/1.0\r\nHost: local\r\nContent-Length: '+str(len(data))+'\r\n\r\n').encode()+data
        res=Mock(raw,('local',1),SimpleNamespace(db=_db or db,address='local')).result
        assert int(res.split()[1])==expected,res[:500]
        return res.split(b'\r\n\r\n',1)[1]
    def add(key,**p):request(expected=303,page=key,**p)
    for key in app.titles:request('/?page='+key)
    day=app.today()
    receipt=dict(action='receive',order_id=app.read('cart')['id'],store='Example',date=day,paid='5.20',packs_rice=1,cost_rice='5',qty_rice=2000,confirmed='yes')
    add('kitchen',**receipt)
    request(expected=400,page='kitchen',**receipt)
    assert app.finance.summary(db)['spent_cents']==520
    add('kitchen',action='use',food='rice',amount=700)
    request(expected=400,page='kitchen',action='waste',food='rice',amount=1301)
    assert len(app.read('inventory')['events'])==2
    add('kitchen',action='label',food='rice',label='{"unit":"g","serving":100,"source":"User label","kcal":340}')
    add('transactions',date=day,category='Gear',cents='40',id='t')
    add('budgets',month=day[:7],category='Groceries',cents='75')
    add('rewards',date=day,program='PC',points=200,transaction_id='t')
    add('recurring',name='Sample',cents='15.50',timing='Monthly')
    assert b'Sample' in request('/?page=recurring')
    assert db.execute('select cents from recurring').fetchone()[0]==1550
    add('bills',name='Internet',due=day,cents='50')
    add('tasks',task='Laundry',every_days=7,last_done=day)
    add('gear',item='Bike',quantity=1,transaction_id='t')
    add('training',activity='Swim',date=day,minutes=35,distance_km=1.5)
    assert db.execute('SELECT COUNT(*) FROM recipes').fetchone()[0]==4
    add('recipes',recipe='Test meal',portions=2,ingredients='a & b',method='Mix')
    add('feedback',recipe='Test meal',date=day,worked='Great',change='Less salt')
    assert b'Less salt' in request('/?page=recipes')
    assert app.daily.goal(db,'2026-12-25')==3000
    add('daily',date=day,steps=10000,water_ml=1500,target_ml=2000)
    assert b'500 short' in request('/') and b'steps' in request('/')
    request(expected=400,page='daily',date=day,steps=1)
    add('daily',record=1,date=day,steps=0)
    assert b'10,000 short' in request('/') and b'Unlogged' in request('/')
    add('notes',title='Recipe',details='<example>')
    assert b'&lt;example&gt;' in request('/?page=notes')
    add('notes',record=1,title='Update')
    add('notes',record=1,action='delete')
    assert not db.execute('select * from notes').fetchall()
    for key in app.titles:request('/?page='+key)
    assert ZipFile(BytesIO(request('/export?year='+day[:4]))).testzip() is None
    assert app.finance.summary(app.connect())['spent_cents']==4520
    add('budgets',month='2031-04',category='Gear',cents='0')
    add('transactions',date='2031-04-20',category='Gear',cents='40',description='April only')
    add('transactions',date='2031-04-21',category='Gear',cents='-12.50')
    add('transactions',date='2031-05-01',category='</script>',cents='5')
    data=app.finance.monthly_data(db)['months']
    assert data['2031-04']['Gear']==dict(limit=0,spent=2750)
    assert data['2031-05']['</script>']==dict(spent=500)
    assert data[day[:7]]['Groceries']==dict(limit=7500,spent=520)
    assert b'April only' in request('/?page=transactions&month=2031-04')
    assert b'April only' not in request('/?page=transactions&month=2031-05')
    assert b'value="2031-04"' in request('/?page=budgets&month=2031-04')
    assert b'\\u003c/script>' in request('/?page=monthly&month=2031-04')
    request('/?page=monthly&month=2031-13',expected=400)
    assert 'Check a purchase' in Path('Finance.html').read_text()
    add('transactions',date='2031-04-01',category='Gear',description='Backdated',cents='2')
    for suffix in ('','&month=2031-04'):
        ledger=request('/?page=transactions'+suffix)
        assert ledger.index(b'April only')<ledger.index(b'Backdated')
        assert b'Net by category' in ledger and b'spendbar' in ledger
    assert b'$29.50' in request('/?page=transactions&month=2031-04')
    add('balances',date='2026-12-01',cents='1000')
    add('budgets',month='2027-01',category='Rent',cents='1500')
    add('budgets',month='2027-02',category='Rent',cents='1500')
    add('budgets',month='2027-03',category='Rent',cents='3000')
    basis,projection=app.finance.cash_projection(db)
    assert basis==('2026-12-01',100000)
    assert projection[2][-1]==100000+sum(row[6] for row in projection)
    assert projection[2][6]<0<projection[2][-1]
    db.execute("INSERT INTO balances(date,cents) VALUES('2027-01-31',123456)")
    assert app.finance.cash_projection(db)[1][1][7]==123456
    add('recurring',name='Cancelled sample',cents='20',status='Cancelled')
    add('recurring',name='Pending sample',cents='25',status='Pending')
    home=request('/')
    assert b'Cancelled sample' not in home and b'Pending sample' not in home
    assert b'Internet' in home and b'Sample' in home and b'What to send and when' in home
    assert b'Unlogged' in home and b'Dated bills' in home
    checkday=app.date(2031,4,2)
    panel=app.reviews.dashboard(db,True,checkday)
    assert '2031-03' in panel and 'No close recorded' in panel and 'href="#monthly"' in panel
    add('notes',topic='Month close',title='2031-03',details='Provisional <outstanding>')
    add('notes',topic='Job',title='2031-04-04 Interview',details='<private>')
    panel=app.reviews.dashboard(db,False,checkday)
    assert 'Provisional &lt;outstanding&gt;' in panel and '&lt;private&gt;' in panel
    assert 'No close recorded' not in panel and 'href="/?page=monthly"' in panel
    assert 'Today · 19:35' in panel and 'Confirm next pay schedule' in panel
    assert app.reviews.next_window('Weekly · Mon',app.date(2026,12,24))==app.date(2026,12,28)
    assert app.reviews.next_window('Monthly · ~3rd invoice',app.date(2026,12,24))==app.date(2027,1,3)
    assert app.reviews.next_window('Month end',app.date(2028,2,10))==app.date(2028,2,29)
    assert app.reviews.next_window('One observation',checkday) is None
    import sqlite3, re
    from datetime import timedelta
    from xml.etree import ElementTree
    old=sqlite3.connect(':memory:')
    old.execute('PRAGMA user_version=1')
    old.execute('CREATE TABLE daily(id INTEGER PRIMARY KEY,date TEXT,steps REAL,water_ml REAL,target_ml REAL,notes TEXT)')
    old.execute("INSERT INTO daily VALUES(1,'2020-01-01',1200,400,1800,'retained')")
    app.daily.init(old)
    app.daily.init(old)
    assert old.execute('select steps,water_ml,notes,kcal from daily').fetchone()==(1200,400,'retained',None)
    old.close()
    add('daily',record=1,date=day,steps=0,water_ml=1100,nutrition_status='Complete',kcal=2120,protein_g=105.5,carbs_g=255,fat_g=70,fibre_g=32,sodium_mg=1125)
    add('daily',record=1,date=day,steps=0,water_ml=1100)
    add('daily',date=(app.date.today()-timedelta(days=1)).isoformat(),steps=4000,water_ml=2100,nutrition_status='Complete',kcal=2150)
    dates,values,targets=app.daily.series(db,app.date.today())
    assert values['steps'][-3:]==[None,4000,0]
    assert app.daily.average(values['steps'][-7:])==2000
    assert app.daily.average(values['protein_g'][-7:])==105.5
    request(expected=400,page='daily',record=1,date=day,kcal='-1')
    charts=app.daily.trends(db,False)
    assert '7-day average 2,000' in charts and '7-day average 1,600' in charts
    assert '7-day average 2,135' in charts and 'Today 105.5 g' in charts
    svgs=re.findall(r'<svg.*?</svg>',charts)
    assert len(svgs)==24
    for svg in svgs:ElementTree.fromstring(svg)
    assert b'Daily trends' in request('/') and b'Calories (kcal)' in request('/?page=daily')
    daily_form=request('/?page=daily')
    assert b'name=record value="1"' in daily_form and b'+250 mL' in daily_form
    assert b'name="water_ml" value="1100.0"' in daily_form
    assert b'Today' in request('/') and b'Yesterday' in request('/')
    assert b'class="quickwater"' not in Path('Household.html').read_bytes()
    assert b'name=record value="2"' in request('/?page=daily&day='+dates[-2])
    assert b'name=record' not in request('/?page=daily&day='+dates[-3])
    request('/?page=daily&day=9999-12-30',expected=400)
    add('daily',record=1,date=day,steps=0,water_ml=1350,kcal='')
    assert tuple(db.execute('select water_ml,kcal,protein_g from daily where id=1').fetchone())==(1350,None,105.5)
    assert app.read('review_schedule')[0]['start']=='19:35'
    add('tasks',task='Test chore',first_due=day,every_days=7)
    task_id=db.execute("select id from tasks where task='Test chore'").fetchone()[0]
    testdata=dict(page='home',action='clean',asof=day,**{f'seen_{task_id}':day,f'tick_{task_id}':'1'})
    assert b'Test chore' in request('/')
    request(expected=303,**testdata)
    assert db.execute('select count(*) from cleaning_log').fetchone()[0]==1
    request(expected=400,**testdata)
    request(expected=400,**dict(testdata,asof='1900-01-01'))
    assert b'1 of 1 checked' in request('/')
    row=db.execute("select * from tasks where id=?",(task_id,)).fetchone()
    assert app.dashboard.window(row,app.date.today()+timedelta(days=7))==app.date.today()+timedelta(days=7)
    del testdata[f'tick_{task_id}']
    testdata[f'was_{task_id}']='1'
    request(expected=303,**testdata)
    assert db.execute('select count(*) from cleaning_log').fetchone()[0]==0
    add('applications',employer='A & B',role='Scientist',stage='Preparing',deadline=day,next_action='Apply')
    assert b'A &amp; B / Scientist' in request('/')
    add('applications',record=1,employer='A & B',role='Scientist',stage='Closed',deadline=day)
    assert b'A &amp; B / Scientist' not in request('/')
    add('debts',account='Test',date=dates[-2],cents='500.22')
    add('debts',account='Test',date=day,cents='400.12')
    assert b'$100.10 paid down' in request('/?page=debts')
    request(expected=400,page='debts',account='TEST',date=day,cents='12')
    foods={'x':dict(name='Example',weekly_use=70,pack=100,unit='g',location='Pantry')}
    cart=dict(id='pending',lines=[dict(id='x',packs=2)])
    assert app.dashboard.coverage(foods,[],cart)[0][0] is None
    counted=[dict(type='count',id='x',delta=20)]
    assert app.dashboard.coverage(foods,counted,cart)[0][:6]==(2,'Example',20,'g',70,200)
    counted.append(dict(type='receipt',id='pending',amounts={'x':200}))
    assert app.dashboard.coverage(foods,counted,cart)[0][:6]==(22,'Example',220,'g',70,0)
    assert b'Estimated cover' in request('/?page=depletion')
    assert '2027-01-28' in app.dashboard.allowance(db,app.date(2026,12,27))
    import phone
    gate=phone.Pairing()
    server=SimpleNamespace(address='local',db=db,pairing=gate)
    def mobile(path='/',body='',cookie='',peer='100.100.100.12'):
        method='POST' if body else 'GET'
        raw=f'{method} {path} HTTP/1.0\r\nHost: local\r\nCookie: {cookie}\r\nContent-Length: {len(body)}\r\n\r\n{body}'.encode()
        return Mock(raw,(peer,42),server).result
    assert b'Pair this phone' in mobile('/export?year=2027')
    assert b'403' in mobile('/pair','code=bad')
    response=mobile('/pair','code='+gate.code)
    assert b'303' in response and b'HttpOnly' in response
    cookie='household_phone='+gate.session
    assert b'Weekly scorecard' in mobile(cookie=cookie)
    assert b'403' in mobile(cookie=cookie,peer='100.100.100.13')
    assert b'403' in mobile(cookie=cookie,peer='192.168.1.5')
    assert b'403' in mobile('/','page=home&token=bad',cookie)
    print('Checklist, history, jobs, debt, stock, payday and phone pairing passed.')
    print('Today and yesterday shortcuts, date lookup, partial edits and check-in time passed.')
    print('Chart rendering, averages, zero, missing data, nutrition and migration passed.')
    print('Overview, bill separation, review dates, close notes and jobs passed.')
    print('Spending charts, newest first, opening balance and rollover passed.')
    print('All sections, receipt sync, stock, edits, duplicate rejection and export passed.')
    # Everything below runs in the isolated project, using fabricated records.
    import json,tarfile,sqlite3
    import planning, organizer, supplies, safeguards
    assert app.daily.status(db.execute("select * from daily where id=1").fetchone(),day)=='Complete'
    add('daily',record=1,date=day,kcal=345,nutrition_status='In progress')
    dates,v,_=app.daily.series(db,app.date.today())
    assert v['kcal'][-1]==345 and app.daily.eligible(v,'kcal')[-1] is None
    assert app.daily.average(app.daily.eligible(v,'kcal')[-7:])==2150
    assert b'In progress' in request('/?page=insights')
    add('templates',name='Snack',kcal='100',protein_g=4)
    add('templates',action='log',meal=1,qty=1.5)
    assert db.execute('select kcal from daily where id=1').fetchone()[0]==495
    add('sessions',date=day,activity='Ride',session='Long')
    assert b'Pack planned snacks' in request('/?page=meals')
    add('training',date=day,entry_type='Planned',minutes=999,activity='Bike')
    assert app.daily.series(db,app.date.today())[1]['training_minutes'][-1]!=999
    add('preferences',mode='Temporary accommodation',pantry='on')
    assert b'Test chore' not in request('/') and b'Test chore' in request('/?page=tasks')
    assert b'Shopping recommendations paused' in request('/?page=shopping')
    add('preferences',mode='Normal')
    tomorrow=str(app.date.today()+timedelta(days=1))
    add('tasks',chore=task_id,action='snooze',until_day=tomorrow)
    add('tasks',chore=task_id,action='early')
    assert db.execute('select count(*) from cleaning_log').fetchone()[0]==1
    add('assets',item='Shoe test',service_km=300,distance_km=400,due=tomorrow)
    add('documents',name='Permit',due=tomorrow)
    assert b'Permit' in request('/') and b'distance threshold reached' in request('/')
    add('accounts',account='Checking test',date=day,kind='Chequing',cents=1000,floor_cents=940)
    add('accounts',account='Savings test',date=day,kind='Savings',cents=40)
    add('flows',name='Transfer',account='Checking test',kind='Transfer',destination='Savings test',date=tomorrow,cents=75,status='Pending')
    add('flows',name='Pay',account='Checking test',kind='Income',date=tomorrow,cents=200,status='Planned')
    add('claims',name='Trip',stage='Issued',cents=200)
    request(expected=400,page='claims',record=1,name='Trip',stage='Deposited',cents=200)
    result={r[0]:r for r in planning.project(db,app.date.today()+timedelta(days=2))[0]}
    assert result['Checking test'][4]==92500 and result['Savings test'][4]==4000
    assert b'Below floor by $15.00' in request('/?page=outlook')
    import record_review
    changes=db.total_changes
    trace={}
    views,_=planning.project(db,app.date.today()+timedelta(days=30),trace)
    assert trace['Checking test']==[(day,100000),(tomorrow,92500)]
    assert trace['Savings test']==[(day,4000)]
    report=planning.calendar_view(db,{})
    assert 'Credits excluded 1' in report and 'Debits reserved 1' in report
    for span in (30,60,90):
        end=str(app.date.today()+timedelta(days=span))
        assert f'until={end}' in report
        result_html=planning.calendar_view(db,dict(until=end))
        assert f'Cash through {end}' in result_html
        for svg in re.findall(r'<svg.*?</svg>',result_html):
            ElementTree.fromstring(svg)
    assert 'Last 7 full days' in app.organizer.today_panel(db,True,app.form)
    review=record_review.panel(db,app.date.today(),[],{'Sample':{'date':'2001-01-01'}},lambda k,v:v)
    assert 'last balance' in review and 'Issued' in review
    assert db.total_changes==changes
    with sqlite3.connect(':memory:') as audit:
        audit.executescript("""
        CREATE TABLE receipt_parts(id, part);
        CREATE TABLE receipt_links(id);
        CREATE TABLE transactions(id, cents);
        INSERT INTO receipt_parts VALUES('a','a'),('a','b');
        INSERT INTO receipt_links VALUES('a'),('b');
        INSERT INTO transactions VALUES('a',100),('b',200);
        """)
        events=[dict(type='receipt',id='a',paid_cents=300)]
        assert not record_review.check_receipts(audit,events)
        audit.execute("INSERT INTO receipt_parts VALUES('ghost','b')")
        audit.execute("INSERT INTO receipt_links VALUES('missing')")
        problems=str(record_review.check_receipts(audit,events))
        assert 'multiple receipts' in problems and 'without receipt' in problems and 'without spending' in problems
        assert 'differs' in str(record_review.check_receipts(audit,[dict(events[0],paid_cents=201)]))
    print('Cash paths, excluded credits, accessible charts and read-only receipt checks passed.')
    add('claims',record=1,name='Trip',stage='Deposited',account='Checking test',deposited=day,cents=200)
    add('funds',name='Rainy day',kind='Emergency',due=tomorrow,cents=300,saved_cents=50)
    assert b'$250.00' in request('/?page=funds') and b'Rainy day' in request('/?page=funds')
    add('flows',name='Rent',account='Checking test',date=tomorrow,cents=1500,category='Rent')
    m={};planning.enrich(db,m)
    assert m[tomorrow[:7]]['Rent']['reserved']==150000
    request(expected=400,page='flows',name='Invalid',account='Checking test',date=tomorrow,cents=10,status='Cleared')
    preview=request(page='inbox',action='preview',capture='Bought toothpaste for $6.99, finished milk, booked dentist for February and need to replace running shoes')
    assert b'item_3' in preview and b'6.99' in preview
    assert not db.execute('select * from inbox').fetchone()
    add('inbox',action='capture',item_0='Toothpaste',kind_0='Expense',cat_0='Household',cost_0='6.99')
    post=dict(page='inbox',action='post',entry=1,date=day,category='Household',cents='6.99')
    request(expected=303,**post)
    request(expected=400,**post)
    assert db.execute('select count(*) from transactions where cents=699').fetchone()[0]==1
    add('products',product='soap',name='Liquid soap',group='Household',unit='each',pack='1',minimum=1,location='Bathroom',barcode='012345678905')
    request(expected=400,page='products',product='soap2',name='Soap',pack=1,unit='each',location='Bathroom',group='Household',barcode='012345678905')
    add('products',product='beans2',name='Test beans',group='Groceries',unit='g',pack=500,location='Pantry',verified='on',serving=100,kcal=200,protein_g=12)
    delivery=dict(order_id='mixed',date=day,store='Test market',item_0='012345678905',cost_0=4,item_1='beans2',cost_1=5,Household='.52',best_1=tomorrow,confirmed='yes')
    original=app.read('inventory')
    request(expected=400,page='receipts',paid=11,**delivery)
    assert app.read('inventory')==original
    add('receipts',paid='9.52',**delivery)
    request(expected=400,page='receipts',paid='9.52',**delivery)
    assert dict(db.execute("select category,cents from transactions where id like 'mixed%'"))=={'Household':452,'Groceries':500}
    app.sync(db)
    assert db.execute("select count(*) from receipt_links where id like 'mixed%'").fetchone()[0]==2
    lots,prices,_=supplies.replay(supplies.load()[1])
    assert lots['soap'][0]['qty']==1 and prices['beans2'][0][1]==1
    add('stock',product='soap',ref=lots['soap'][0]['ref'],action='open')
    assert b'Last opened' in request('/?page=stock') and b'Test beans' in request('/?page=shopping')
    before=app.read('inventory')
    cook=dict(title='Bean pot',action='cook',fridge=1,freezer=1,confirmed='yes')
    request(expected=400,page='batches',ingredients='beans2 100\nbeans2 600',**cook)
    assert app.read('inventory')==before
    add('batches',ingredients='beans2 400',**cook)
    assert supplies.replay(supplies.load()[1])[0]['beans2'][0]['qty']==100
    add('batches',action='Eat & log',source='fridge',batch=1,qty=1)
    assert db.execute('select kcal from daily where id=1').fetchone()[0]==895
    request(expected=400,page='batches',action='Eat & log',source='fridge',batch=1,qty=1)
    def undo():
        latest=db.execute('select max(id) from journal where undone=0').fetchone()[0]
        add('backups',action='undo',number=latest)
    undo()
    assert db.execute('select kcal from daily where id=1').fetchone()[0]==495
    undo()
    assert app.read('inventory')==before and not db.execute('select * from prepared').fetchone()
    undo();undo()
    assert app.read('inventory')==original and not db.execute("select * from transactions where id like 'mixed%'").fetchone()
    add('receipts',paid='9.52',**delivery)
    for f in safeguards.ROOT.glob('day-*.sqlite3'):
        assert sqlite3.connect(f).execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    with tarfile.open(next(safeguards.ROOT.glob('week-*'))) as archive:
        assert 'inventory.json' in archive.getnames()
    with ZipFile(next(safeguards.ROOT.glob('finance-*'))) as z:assert z.testzip() is None
    for key in app.titles:request('/?page='+key)
    print('Modes, chores, health, cash, inbox, mixed receipts, portions, undo and archive checks passed.')
    rid=db.execute("SELECT id FROM flows WHERE name='Rent'").fetchone()[0]
    add('flows',action='settle',movement=rid,paid=day)
    request(expected=400,page='flows',action='settle',movement=rid,paid=day)
    m=app.finance.monthly_data(db)['months'];planning.enrich(db,m)
    assert m[day[:7]]['Rent']['settled']==m[day[:7]]['Rent']['spent']==150000
    assert not m[day[:7]]['Rent'].get('reserved')
    assert len([r for r in planning.movements(db,app.date.today()) if r[1]=='Rent'])==1
    undo()
    assert db.execute("select 1 from transactions where category='Rent'").fetchone() is None
    assert db.execute("select status from flows where id=?",(rid,)).fetchone()[0]=='Planned'
    assert sorted(t for keys in organizer.GROUPS.values() for t in keys.split())==sorted(app.titles)
    with db:
        db.execute("INSERT INTO imports VALUES('fixture')")
        db.execute("INSERT INTO recurring(name,cents,status) VALUES('Sample refund',123456,'Pending')")
        db.execute("INSERT INTO recurring(name,cents,status) VALUES('Example payroll',500000,'Income estimate')")
        db.execute("DELETE FROM settings")
        organizer.init(db)
        organizer.init(db)
    assert db.execute("SELECT count(*) FROM flows WHERE kind='Income' AND name='Example payroll'").fetchone()[0]==7
    assert app.finance.monthly_data(db)['pending']==123456
    rid=db.execute("select id from claims where name='Sample refund'").fetchone()[0]
    add('claims',record=rid,name='Sample refund',cents='1234.56',stage='Deposited',account='Checking test',deposited=day)
    assert app.finance.monthly_data(db)['pending'] is None
    undo()
    assert app.finance.monthly_data(db)['pending']==123456
    assert b'2027-01' in request('/?page=monthly&month=2027-01')
    assert db.execute("PRAGMA integrity_check").fetchone()[0]=='ok'
    print('Settlement, reversal, import migration and reimbursement exclusion passed.')
    import spending
    def tap(d,ml,nonce,origin='daily',status=200,today_only=0):
        raw=request(expected=status,page='daily',action='water',date=d,ml=ml,tap_id=f'{nonce:032x}',origin_view=origin,today_only=today_only)
        if status==200:return json.loads(raw)
    def log(d):return dict(db.execute('SELECT * FROM daily WHERE date=?',(d,)).fetchone())
    prior=log(day)
    first=tap(day,250,201,'home')
    assert first['ml']==(prior["water_ml"] or 0)+250 and 'trends' in first
    assert dict(prior,water_ml=first['ml'])==log(day)
    assert tap(day,250,201)['ml']==first['ml']
    tap(day,750,201,status=400)
    tap(day,999,202,status=400)
    tap(tomorrow,250,202,status=400)
    second=tap(day,500,203)
    assert second['ml']==first['ml']+500 and 'ledger' in second
    request(expected=400,page='daily',record=second['record'],date=day,water_saved=int(first['ml']),water_ml=first['ml'])
    undo()
    assert log(day)==dict(prior,water_ml=first['ml'])
    d=str(app.date.today()-timedelta(days=45))
    tap(d,250,204,status=400,today_only=1)
    new=tap(d,750,205)
    assert log(d)['water_ml']==750 and log(d)['steps'] is None and log(d)['kcal'] is None
    add('daily',date=d,record=new['record'],steps=123,water_ml=750,water_saved=750)
    assert log(d)['water_ml']==750 and log(d)['steps']==123
    for url in ['/','/?page=daily']:
        html=request(url)
        assert b'data-ml="250"' in html and b'fetch(' in html and b'water_saved' in html
    assert b'water_saved' not in Path('Household.html').read_bytes()
    print('Water tap replay, preservation, selected date, manual save, stale form protection and undo passed.')
    add('transactions',date='2020-01-15',category='Subscriptions',description='Demo',cents=50,subcategory='Research tools')
    add('transactions',date='2020-01-16',category='Subscriptions',description='Demo',cents=-10,subcategory='Research tools')
    for category in ['Income','Transfer','Credit card payment','Reimbursement']:
        add('transactions',date='2020-01-01',category=category,cents=50)
    add('transactions',date='2020-01-18',category='Groceries',cents=30,description='Market')
    add('transactions',date='2020-01-20',category='Interest',cents=20,description='Credit interest',account='Card A')
    add('notes',title='2019-11',topic='Month close',details='Reconciled with bank')
    add('notes',title='2019-12',topic='Month close',details='Provisional')
    data=spending.data(db,app.date(2020,1,19))
    assert data['closed']==['2019-11']
    assert sum(r[-1] for r in data['rows'])==7000
    assert {r[2] for r in data['rows']}=={'Market','Research tools'}
    assert 'Card A · Credit interest' in str(spending.data(db,app.date(2020,1,20)))
    for page in ['home','monthly','transactions']:
        response=request('/?page='+page)
        assert b'Spending trends' in response and b'id="expense-data"' in response and b'__EXPENSE_PANEL__' not in response
    assert b'__DATA__' not in request('/?page=monthly')
    assert br'\u003c/script>' in request('/?page=monthly')
    assert 'water_saved' not in Path('Finance.html').read_text()
    assert ZipFile(BytesIO(request('/export?year=2020'))).testzip() is None
    print('Spending cutoffs, refunds, splits, subcategories, reconciled coverage and exports passed.')
    # Daily weights are independent of nutrition, water and completed sessions.
    import weighins,toronto_weather as weather
    from unittest.mock import patch
    from datetime import datetime
    before=log(day)
    weigh=dict(page='daily',action='weigh',date=day,weight_saved='',weight_kg='72.35')
    assert b'Save weight' in request('/') and b'weight_saved' in request('/?page=daily')
    assert b'No weigh-ins' in request('/')
    for invalid in ('','0','-5','nan','inf','-inf','abc'):
        request(expected=400,**dict(weigh,weight_kg=invalid))
    request(expected=400,**dict(weigh,date=tomorrow))
    request(expected=400,**dict(weigh,date=dates[-2]))
    request(expected=400,page='daily',date=day,record=before['id'],weight_kg='0')
    assert log(day)==before
    response=mobile('/',urlencode(dict(weigh,token=app.TOKEN)),cookie)
    assert b'303' in response and b'Location: /?page=home&saved=1' in response
    assert log(day)==dict(before,weight_kg=72.35)
    assert b'72.35 kg' in request('/') and b'Update weight' in mobile(cookie=cookie)
    assert b'value="72.35"' in request('/?page=daily')
    assert b'weight_saved' not in Path('Household.html').read_bytes()
    request(expected=400,**weigh)
    request(expected=400,page='daily',date=day,record=before['id'],weight_saved='',weight_kg='')
    request(expected=303,**dict(weigh,weight_saved='72.35',weight_kg='72.15'))
    assert log(day)==dict(before,weight_kg=72.15)
    undo()
    assert log(day)==dict(before,weight_kg=72.35)
    tap(day,250,777)
    assert log(day)==dict(before,weight_kg=72.35,water_ml=before['water_ml']+250)
    undo()
    undo()
    assert log(day)==before
    # Also handle a first weigh-in before any other data for today.
    with db:
        db.execute('SAVEPOINT new_morning')
        db.execute('DELETE FROM daily WHERE date=?',(day,))
        app.update(db,weigh)
        assert log(day)['nutrition_status']=='No data' and log(day)['water_ml'] is None
        assert log(day)['weight_kg']==72.35
        db.execute('ROLLBACK TO new_morning')
        db.execute('RELEASE new_morning')
    assert log(day)==before
    with db:
        for offset in range(14):
            when=str(app.date.today()-timedelta(days=offset))
            if offset!=2:
                app.update(db,dict(page='training',activity='Weigh-in',date=when,entry_type='Completed',
                                   weight_kg='71' if offset>=7 else '70'))
        app.update(db,dict(page='training',activity='Weigh-in',date=day,entry_type='Completed',weight_kg='72'))
        app.update(db,dict(page='training',activity='Weigh-in',date=day,entry_type='Planned',weight_kg='150'))
    assert weighins.history(db,app.date.today(),1)[1]==[71]
    assert b'From training' in request('/')
    request(expected=303,**dict(weigh,weight_kg='70'))
    dates,v,_=app.daily.series(db,app.date.today())
    assert v['weight_kg'][-3:]==[None,70,70]
    assert weighins.week(v['weight_kg'])==(70,6)
    assert weighins.rolling([100]+[None]*26+[69,71],28)==(70,2)
    assert weighins.rolling([70]+[None]*28,28)==(None,0)
    assert 'Latest weight · 70.0 kg' in app.routines.render(db,'training')
    assert weighins.week([80]+[None]*6+[70])==(None,1)
    assert '-1.00 kg vs previous 7 days (7/7)' in weighins.summary(v['weight_kg'])
    assert 'vs previous' not in weighins.summary([70]*7+[69]*3+[None]*4)
    assert b'6/7 weight' in request('/') and b'90 days' in request('/?page=insights')
    for num in (7,14,28,30):
        plot=weighins.chart(dates,v['weight_kg'],num)
        assert '28-day average' in plot and '28-day avg.' in plot
        assert '7-day average 70.0 kg' in plot and 'Goal' not in plot
        ElementTree.fromstring(re.search(r'<svg.*?</svg>',plot)[0])
    assert 'weight_kg' not in json.dumps(__import__('briefing').summary(db))
    print('Weigh-in, one value per day, phone, preservation, stale forms, undo, missing days and rolling trends passed.')

    # No actual network calls. Force a Toronto calendar rollover and a failed refresh.
    with tempfile.TemporaryDirectory() as folder, patch.object(weather,'CACHE',Path(folder)/'sample.json'), patch.object(weather,'datetime',wraps=datetime) as clock:
        clock.now.return_value=datetime(2026,12,27,23,58,tzinfo=weather.ZONE)
        fixture=dict(time=['2026-12-27','2026-12-28'],weather_code=[71,2],
                     temperature_2m_min=[-6,-3],temperature_2m_max=[1,4],
                     precipitation_probability_max=[70,None],wind_speed_10m_max=[26,15])
        with patch.object(weather,'urlopen',return_value=BytesIO(json.dumps({'daily':fixture}).encode())) as fetch:
            weather.refresh()
            weather.refresh()
            fetch.assert_called_once_with(weather.URL,timeout=3)
            assert 'America%2FToronto' in weather.URL and 'weight' not in weather.URL
            server.live_forecast=True
            home=mobile(cookie=cookie).decode()
            assert home.index('<b>Toronto forecast</b>')<home.index('Update weight')
            assert 'Light snow' in home and 'High 1°C' in home and '70%' in home
            app.snapshot(db)
            assert 'Light snow' in Path('Household.html').read_text()
            assert '<div class="forecast">' not in Path('Finance.html').read_text()
            assert fetch.call_count==1
        with patch.object(weather,'download',side_effect=TimeoutError) as fail:
            clock.now.return_value=datetime(2026,12,28,0,1,tzinfo=weather.ZONE)
            weather.refresh()
            weather.refresh()
            fallback=weather.panel()
            assert fail.call_count==1 and 'Earlier forecast' in fallback and 'High 4°C' in fallback
            assert 'Light snow' not in fallback and 'None' not in fallback
            clock.now.return_value=datetime(2026,12,29,0,1,tzinfo=weather.ZONE)
            weather.refresh()
            assert fail.call_count==2 and 'Unavailable today' in weather.panel()
        weather.CACHE.write_text('broken')
        with patch.object(weather,'download',return_value=fixture):
            weather.refresh()
            assert 'Unavailable today' in weather.panel()
        assert not weather.valid([1,0,4,float('nan'),3])
        assert not weather.valid([1,0,'<script>',50,3])
    print('Toronto forecast, once per local date, offline snapshots, malformed values, fallback and timeout passed.')
    import test_links
    db.close()
    test_links.run(app,request)
