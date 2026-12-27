"""Only run from the isolated test harness."""
import io,base64,zipfile,json,sqlite3,tempfile,os,sys
from pathlib import Path
from datetime import date,timedelta
def run(app,request):
    assert '--isolated' in sys.argv and Path('.isolated').is_file()
    import ledger,briefing,vitals,intake,bridge
    p=Path('household.sqlite3')
    p.rename('earlier.sqlite3')
    Path('inventory.json').write_text('{"events":[]}')
    db=app.connect()
    now=date.today()
    day=str(now); month=day[:7]
    def add(k,**row):
        with db:app.update(db,dict(page=k,**row))
    def refuse(f):
        try:f()
        except (ValueError,sqlite3.Error):return
        raise AssertionError('Unsafe operation accepted')
    add('transactions',id='e1',date=day,category='Gear',description='Runner',cents='35',account='CHECK')
    add('transactions',id='r1',date=day,category='Gear',description='Refund',cents='-2',account='CHECK')
    add('flows',date=day,kind='Payment',name='Matched charge',category='Gear',transaction_id='e1',account='CHECK',status='Cleared',cents='35')
    add('flows',date=day,kind='Income',name='Estimate',account='CHECK',status='Pending',cents='9900')
    add('budgets',month=month,category='Gear',cents='50')
    with db:
        for key,category,cents,exp in [('p','Payroll',-210000,0),('d','Debt payment',5500,0),('e1','Gear',3500,1),('t','Transfer',123400,0)]:
            db.execute('INSERT INTO bank_history values (?,?,?,?,?,?,?)',(key,day,'CHECK','Example',category,cents,exp))
        db.execute("INSERT INTO bank_history values ('v',?,'CHECK','Visa payment','Debt payment',50000,0)",(day,))
    rows,limits,errors=ledger.rows(db,month)
    t=ledger.totals(rows)
    assert t['Spending']==3300 and t['Difference']==201200 and t['Incoming']==210000 and not errors,t
    excel=app.finance.export(db,day[:4])
    assert not ledger.change_plan(app,db,ledger.extract(base64.b64encode(excel),month),month)
    from xml.etree import ElementTree as ET
    with zipfile.ZipFile(io.BytesIO(excel)) as src:
        style_count=len(ET.fromstring(src.read('xl/styles.xml')).find('{*}cellXfs'))
        for name in src.namelist():
            if name.startswith('xl/worksheets/'):
                assert all(0<=int(c.get('s','0'))<style_count for c in ET.fromstring(src.read(name)).findall('.//{*}c'))
    # Modify the numeric limit in a real OOXML archive. Keep stable keys untouched.
    out=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(excel)) as src,zipfile.ZipFile(out,'w') as dest:
        for f in src.namelist():
            body=src.read(f)
            if f=='xl/worksheets/sheet3.xml':body=body.replace(b'<v>50.00</v>',b'<v>90.00</v>')
            dest.writestr(f,body)
    edited=ledger.extract(base64.b64encode(out.getvalue()),month)
    assert len(ledger.change_plan(app,db,edited,month))==1
    b64=base64.b64encode(out.getvalue()).decode()
    review=request(_db=db,page='worksheet',action='review',xls=b64,month=month)
    assert b'Save 1 changes' in review and db.execute('select cents from budgets').fetchone()[0]==5000
    request(expected=303,_db=db,page='worksheet',action='apply',changes=json.dumps(edited),month=month)
    request(expected=400,_db=db,page='worksheet',action='apply',changes=json.dumps(edited),month=month)
    assert db.execute('select cents from budgets').fetchone()[0]==9000
    refuse(lambda:add('worksheet',action='apply',changes=json.dumps(edited),month=month))
    locked=next(x for x in rows if x[-2]=='T:e1')
    locked[2]='Edited'
    refuse(lambda:ledger.change_plan(app,db,[locked],month))
    new=[day,'Income','New deposit','','','CHECK','1.10','','']
    add('worksheet',action='apply',changes=json.dumps([new]),month=month)
    refuse(lambda:add('worksheet',action='apply',changes=json.dumps([new]),month=month))
    assert ledger.totals(ledger.rows(db,month)[0])['Incoming']==210110
    assert db.execute('select count(*) from transactions').fetchone()[0]==2
    add('daily',date=day,water_ml='500',steps='10',kcal='77',nutrition_status='In progress',notes='PRIVATE_RAW_NOTE')
    row=dict(kind='applied',day=day,ref='gmail:example1234',employer='Example',role='Scientist',label='Example submitted')
    bill=dict(kind='paid',day=day,ref='gmail:example1235',label='Runner',cents=3500,currency='CAD')
    doc=dict(kind='receipt',ref='gmail:example1236',day=day,label='PC receipt',order_id='demo22',currency='CAD',
        final=True,paid_cents=525,Groceries_adjustment_cents=25,lines=[dict(sku='rice',packs=1,line_cents=500,amount=2000,unit='g')])
    other=dict(kind='refund',ref='gmail:example1237',day=day,label='Refund pending',cents=1700,currency='CAD')
    batch=[row,bill,doc,other]
    refuse(lambda:bridge.import_rows(db,[row,dict(bill,currency='USD')]))
    assert db.execute('select count(*) from evidence').fetchone()[0]==0
    assert db.execute('select count(*) from applications').fetchone()[0]==0
    bridge.import_rows(db,batch);bridge.import_rows(db,batch)
    assert db.execute('select count(*) from evidence').fetchone()[0]==4
    assert db.execute('select count(*) from applications').fetchone()[0]==1
    assert db.execute('select count(*) from claims').fetchone()[0]==0
    assert db.execute('select count(*) from transactions').fetchone()[0]==2
    assert 'Possible match' in db.execute("select result from evidence where kind='paid'").fetchone()[0]
    assert 'Review' in app.page(db,{'page':'evidence'})
    assert 'Record $5.25 once' in app.page(db,{'page':'evidence'})
    assert not app.read('inventory')['events']
    assert intake.receipt(db,dict(doc,paid_cents=5250))[0] is None
    assert intake.receipt(db,dict(doc,lines=[dict(sku='unknown',packs=1,line_cents=500)]))[0] is None
    accept=dict(action='accept_pc',ref=doc['ref'],account='CHECK')
    refuse(lambda:add('receipts',**accept))
    add('receipts',confirmed='yes',**accept)
    app.safeguards.committed()
    refuse(lambda:add('receipts',confirmed='yes',**accept))
    assert len(app.read('inventory')['events'])==1 and db.execute("select cents from transactions where id='demo22'").fetchone()[0]==525
    assert db.execute('select count(*) from receipt_parts').fetchone()[0]==1
    stamp=day+' 10:10:00 -0500'
    raw='<HealthData>'+''.join('<Record type="HKQuantityTypeIdentifier'+k+'" value="'+v+'" unit="'+unit+'" sourceName="Watch" startDate="'+stamp+'" endDate="'+stamp+'"/>' for k,v,unit in [('StepCount','15','count'),('RestingHeartRate','48','count/min'),('HeartRateVariabilitySDNN','62','ms')])
    raw+='<Record type="HKCategoryTypeIdentifierSleepAnalysis" sourceName="Watch" value="HKCategoryValueSleepAnalysisAsleepCore" startDate="'+day+' 00:00:00 -0500" endDate="'+day+' 06:30:00 -0500"/>'
    raw+='<Workout workoutActivityType="HKWorkoutActivityTypeRunning" duration="20" durationUnit="min" startDate="'+stamp+'" endDate="'+day+' 10:30:00 -0500" sourceName="Watch"/></HealthData>'
    with zipfile.ZipFile('health.zip','w') as z:z.writestr('apple_health_export/export.xml',raw)
    m,s=vitals.read('health.zip',now,now)
    changes,w=vitals.changes(db,m,s)
    assert m[now]['sleep_hours']==6.5 and len(w)==1 and len(changes)==2
    for _,entry in changes:
        with db:app.update(db,entry)
    assert not vitals.changes(db,m,s)[0]
    r=db.execute('select * from daily').fetchone()
    assert (r['rhr'],r['hrv_ms'],r['water_ml'],r['steps'],r['kcal'],r['nutrition_status'])==(48,62,500,10,77,'In progress')
    Path('activity.csv').write_text('Date,Activity Type,Time,Steps\n'+day+',Cycling,00:25:00,1234\n')
    daily,wkt=vitals.read('activity.csv',now,now)
    assert wkt[0][2]==25 and not daily
    Path('daily.csv').write_text('Date,Steps,Sleep Hours,Resting Heart Rate,HRV (ms)\n'+day+',1234,7.5,47,60\n')
    daily,wkt=vitals.read('daily.csv',now,now)
    assert not wkt and daily[now]=={'steps':1234,'sleep_hours':7.5,'rhr':47,'hrv_ms':60}
    cache=json.dumps(briefing.summary(db))
    assert all(x not in cache for x in ['CHECK','PRIVATE_RAW_NOTE','210000','Scientist','example123','balance','HRV','Runner','receipt','steps": 10'])
    assert 'Money sheet' in app.page(db,{'page':'worksheet'})
    print('Passed · payroll, credits, exclusions, Excel round trip, stale/linked edits, Gmail replay, applications, PC Express, health and privacy')
    review_checks(app,db,request,day)
    db.close()

def review_checks(app,db,request,day):
    import reviewbox,ledger
    def submit(expected=303,**p):
        return request(_db=db,expected=expected,**p)
    def inbox(key):return db.execute('SELECT * FROM inbox WHERE id=?',(key,)).fetchone()
    def tx(key):return db.execute('SELECT * FROM transactions WHERE id=?',(key,)).fetchone()
    counts=lambda:db.execute('SELECT count(*),sum(cents) FROM transactions').fetchone()[:]
    before=counts()
    submit(page='inbox',item='Example & item',kind='Note',amount_cents='8.95',due=day,notes='first',status='Open')
    last=db.execute('SELECT max(id) FROM inbox').fetchone()[0]
    html=request(f'/?page=inbox&edit={last}',_db=db)
    assert b'Edit details' in html and b'class=edit-item open' in html and b'Example &amp; item' in html
    args=dict(page='inbox',record=last,version=reviewbox.version(inbox(last)))
    submit(action='save_item',**args,item='Corrected',notes='second',kind='Note',category='paid',status='Open',amount_cents='11.50',due='')
    assert inbox(last)['amount_cents']==1150 and not inbox(last)['due'] and inbox(last)['notes']=='second'
    submit(400,action='finish',**args)
    for cmd,state in [('finish','Done'),('reopen','Open'),('dismiss','Dismissed'),('reopen','Open')]:
        submit(page='inbox',record=last,version=reviewbox.version(inbox(last)),action=cmd)
        assert inbox(last)['status']==state and before==counts()
    # A credit in January against a December purchase, plus a partial follow-up credit.
    for key,d,n,acct in [('test-dr','2021-12-12','30','Example'),('test-cr','2022-01-05','-20','Example'),('test-extra','2022-01-06','-11','Example'),('test-acct','2021-12-11','30','Other')]:
        submit(page='transactions',id=key,date=d,cents=n,description='Demo',category='Example',account=acct)
    before=counts()
    credit=tx('test-cr');eligible=ledger.possible_purchases(db,credit)
    assert [x['id'] for x in eligible]==['test-dr']
    p=dict(page='worksheet',action='match_refund',credit='test-cr',month='2022-01',credit_version=ledger.revision(credit),purchase_version=ledger.revision(eligible[0]))
    submit(400,**dict(p,purchase_version='stale'))
    submit(**p);submit(400,**p)
    assert before==counts() and not ledger.possible_purchases(db,tx('test-extra'))
    for m in ['2021-12','2022-01']:
        assert list(ledger.paired_rows(db,m))[0][1]['net']==1000
        assert b'Net cost' in request('/?page=worksheet&month='+m,_db=db)
    assert list(ledger.matched_export(db,'2022'))[0][7]==1000
    submit(400,page='transactions',record='test-dr',action='delete')
    submit(**dict(p,action='unlink_refund',purchase='test-dr'))
    assert not list(ledger.paired_rows(db,'2021-12')) and counts()==before
    with db:app.update(db,dict(page='evidence',action='stage',records=json.dumps([dict(ref='gmail:credit123',kind='refund',day='2022-01-05',label='Example credit',currency='CAD',cents=2000)])),'Local intake')
    rid=db.execute("SELECT inbox_id FROM evidence WHERE ref='gmail:credit123'").fetchone()[0]
    p=dict(page='inbox',action='match_item',record=rid,version=reviewbox.version(inbox(rid)),tx='test-cr',tx_version=reviewbox.version(credit))
    submit(400,**dict(p,tx='test-dr'))
    submit(**p);submit(400,**p)
    assert inbox(rid)['status']=='Done' and counts()==before
    assert 'Matched · 2022-01-05 · Example' in app.page(db,{'page':'evidence'})
    submit(page='inbox',record=rid,action='unlink_item',version=reviewbox.version(inbox(rid)))
    assert inbox(rid)['status']=='Open' and counts()==before
    print('Passed · inline Inbox edits, history, source links, duplicate and stale actions, partial and cross-month refunds')
