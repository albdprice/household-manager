import preferences as pref, migrations
import daily, spending, ledger as bookgrid, intake, reviewbox, weighins, toronto_weather
"""Household dashboard and local editor. Run with Python 3.9+."""
import os, json, sqlite3, secrets, subprocess, sys, tempfile, math, webbrowser
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from html import escape
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit
import finance, routines, meals, reviews, dashboard, organizer, planning, supplies, safeguards
ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)
TOKEN=secrets.token_urlsafe()
def read(name): return json.loads(Path(name+'.json').read_text())
def h(x): return escape(str(x if x is not None else ''))
def cash(x): return f'${x/100:,.2f}'
def check(ok,msg):
    if not ok: raise ValueError(msg)
def today(): return date.today().isoformat()
schema={**dashboard.SCHEMAS,**daily.SCHEMAS,'recurring':dict(name='text',cents='number',timing='text',status='text',source='text'),
'balances':dict(date='date',cents='number'),
'transactions':dict(id='text',date='date',category='text',description='text',cents='number',account='text',subcategory='text'),
'budgets':dict(month='month',category='text',cents='number'),
'bills':dict(name='text',due='date',cents='number',frequency='text'),
'rewards':dict(date='date',program='text',points='number',cents='number',transaction_id='text'),
**routines.SCHEMAS,
'notes':dict(title='text',topic='text',details='text')}
titles=dict(home='Overview',kitchen='Kitchen',meals='Meal prep',recipes='Recipes',feedback='Feedback',daily='Daily check-in',monthly='Monthly finances',transactions='Spending',budgets='Budgets',balances='Chequing',bills='Bills',recurring='Recurring',history='Bank history',rewards='Rewards',tasks='Cleaning',depletion='Grocery forecast',debts='Debt balances',applications='Applications',gear='Clothing & gear',training='Training',notes='Notes')
hint=dict(**daily.HINTS,applications='One entry per role. Update stage, dates and next action as you go. Close a role to take it off the active list.',debts='Enter a dated outstanding balance for each account, including zero when paid off. Use the same name each time. Payments are separate.',tasks='Set First due and an interval for the checklist. Leave Last done empty for scheduled chores. Calendar reminders and the local schedule are separate after setup.',balances='Record one primary balance per date. Each month-end balance resets the following month in the draft. This does not post income or spending.',recurring='Reference amounts per occurrence. Review and observed rows are reminders to verify. Edit for new prices or cancellations. No automatic posting. Use Bills for confirmed upcoming dates.',transactions='Spending trends use recorded items. Use a consistent optional subcategory or leave it blank to group by service, merchant or account. Use Income for pay and Transfer for transfers. Enter CAD expenses as positive and income or refunds as negative. Leave ID blank to generate one. Grocery receipts appear automatically.',budgets='One CAD limit per category per month. Match spending categories exactly, e.g. Groceries.',bills='Track the next due date. After payment, log the expense and edit the due date. Frequency is a reminder only.',rewards='Use positive points earned or negative points redeemed. Enter the CAD value redeemed, or zero. Link the purchase ID if available.',notes='Search recipe changes, household instructions and manual locations here. Keep sensitive account details out.')
schema.update(organizer.SCHEMAS)
titles.update(organizer.TITLES,home='Today',worksheet='Money sheet',evidence='Mail & imports')
hint.update(organizer.HINTS)
def connect():
    pref.require_installation()
    db=sqlite3.connect('household.sqlite3')
    db.row_factory=sqlite3.Row
    try:
        return _initialize(db)
    except BaseException:
        db.rollback()
        db.close()
        raise

def _initialize(db):
    migrations.prepare(db)
    finance.init(db)
    db.execute('CREATE TABLE IF NOT EXISTS debts(id INTEGER PRIMARY KEY AUTOINCREMENT,account TEXT NOT NULL,date TEXT NOT NULL,cents INTEGER NOT NULL,notes TEXT)')
    for key in ['applications',*routines.SCHEMAS,*daily.SCHEMAS,'notes']:
        cols=','.join(k+(' REAL' if t=='number' else ' TEXT') for k,t in schema[key].items())
        db.execute(f'CREATE TABLE IF NOT EXISTS {key}(id INTEGER PRIMARY KEY AUTOINCREMENT,{cols})')
    db.execute('CREATE TABLE IF NOT EXISTS receipt_links(id TEXT PRIMARY KEY)')
    daily.init(db)
    dashboard.init(db)
    organizer.init(db)
    intake.init(db)
    reviewbox.init(db)
    migrations.finish(db)
    db.commit()
    if any(e['type']=='receipt' and not linked(db,e['id']) for e in read('inventory')['events']):
        with db,safeguards.track(db,'receipts import','Kitchen'):sync(db)
    safeguards.committed()
    safeguards.rotation(db)
    return db
def sync(db):
    for e in read('inventory')['events']:
        if e['type']!='receipt' or linked(db,e['id']): continue
        total=e.get('paid_cents',sum(i['line_cents'] for i in e['lines'])+e.get('tax_cents',0)+e.get('fees_cents',0)-e.get('redemption_cents',0))
        check(type(total)==int and total>=0,'Check receipt paid_cents')
        parts=e.get('parts',{'Groceries':total})
        check(parts and set(parts)<={'Groceries','Household'} and all(type(v)==int and v>=0 for v in parts.values()) and sum(parts.values())==total,'Check receipt splits.')
        for index,(cat,value) in enumerate(parts.items()):
            rid=e['id']+('-split' if index else '')
            db.execute('INSERT INTO transactions(id,date,category,description,cents,account) VALUES(?,?,?,?,?,?)',(rid,e['date'],cat,e.get('store','Receipt'),value,e.get('account','')))
            db.execute('INSERT INTO receipt_links VALUES(?)',(rid,))
            db.execute('INSERT INTO receipt_parts VALUES(?,?)',(e['id'],rid))
def linked(db,rid): return db.execute('SELECT 1 FROM receipt_links WHERE id=?',(rid,)).fetchone()
def money(v):
    d=Decimal(v)*100
    check(d.is_finite() and abs(d)<10**13 and d==int(d),'Enter dollars with at most two decimal places.')
    return int(d)
def update(db,p,source='Project'):
    check(p['page'] in titles,'Unknown page.')
    if not db.in_transaction and (safeguards.ROOT/'pending.json').exists():safeguards.init(db)
    subject=p['page']+' '+p.get('action',('edit' if p.get('record') else 'add'))
    with safeguards.track(db,subject,source):
        app=sys.modules[__name__]
        if p['page']=='inbox' and p.get('action') in ('save_item','finish','dismiss','reopen','match_item','unlink_item'):
            reviewbox.action(app,db,p)
        elif p['page']=='worksheet' and p.get('action') in ('match_refund','unlink_refund'):
            bookgrid.match_refund(db,p)
        elif p['page']=='worksheet':
            check(p.get('action')=='apply','Preview worksheet edits first.')
            edits=bookgrid.change_plan(app,db,json.loads(p['changes']),p['month'])
            check(edits,'No changes to apply.')
            for _,_,_,entry in edits:_update(db,entry)
        elif p['page']=='evidence':
            check(source=='Local intake' and p['action']=='stage','Use local intake for source records.')
            for row in json.loads(p['records']):intake.record(app,db,row)
        elif p['page']=='receipts' and p.get('action')=='accept_pc':intake.accept(app,db,p)
        elif not organizer.special(app,db,p):_update(db,p)
def _update(db,p):
    key=p['page']
    if key=='daily' and p.get('action')=='water':return daily.add_water(db,p)
    if key=='daily' and p.get('action')=='weigh':
        return weighins.save_today(db,p,date.today())
    if key=='daily' and 'weight_saved' in p:
        weighins.check_saved(organizer.get(db,'SELECT weight_kg FROM daily WHERE date=?',(p['date'],)),p)
    if key=='daily' and 'water_saved' in p:
        current=organizer.get(db,'SELECT water_ml FROM daily WHERE date=?',(p['date'],))
        check(p['water_saved']==('' if current is None else str(int(current))),'Water changed elsewhere. Review the latest total before saving this day.')
    if key=='home' and p.get('action')=='clean':
        return dashboard.save_checks(db,p,date.today())
    if key=='kitchen':
        action=p['action']
        if action=='receive':
            order=read('cart')
            lines=[]
            for k in read('nutrition')['foods']:
                packs=int(p.get('packs_'+k,0))
                check(packs>=0,'Negative pack count.')
                if packs:
                    line=dict(id=k,packs=packs,line_cents=money(p['cost_'+k]))
                    check(line['line_cents']>=0,'Check line total.')
                    if p.get('qty_'+k):line['amount']=float(p['qty_'+k])
                    lines.append(line)
            check(lines and p.get('confirmed')=='yes','Confirm the delivered items.')
            supplies.actual(p['date'])
            order.update(status='received',date=p['date'],id=p['order_id'].strip(),store=p['store'],lines=lines)
            check(isinstance(order,dict) and isinstance(order.get('id'),str) and order['id'].strip() and order.get('status')=='received' and order.get('currency')=='CAD','Check receipt ID, CAD currency and received status.')
            check(not db.execute('SELECT 1 FROM transactions WHERE id=?',(order['id'],)).fetchone(),'Purchase ID already exists.')
            order['paid_cents']=money(p['paid'])
            check(order['paid_cents']>=0,'Enter a nonnegative payment.')
            with tempfile.TemporaryDirectory() as d:
                f=Path(d)/'receipt.json'
                f.write_text(json.dumps(order))
                run(action,str(f))
            sync(db)
        elif action=='label':
            data=read('nutrition')
            food=data['foods'][p['food']]
            label=json.loads(p['label'])
            check(isinstance(label,dict) and label.get('unit') and label.get('source') and label.get('serving',0)>0,'Provide serving, unit and source.')
            for field in ('kcal','protein_g','carbs_g','fat_g','fibre_g','sodium_mg','serving'):
                if field in label: check(type(label[field]) in (float,int) and math.isfinite(label[field]) and label[field]>=0,'Invalid nutrient value.')
            food['label']=label
            path=Path('nutrition.json')
            path.with_suffix('.bak').write_bytes(path.read_bytes())
            tmp=path.with_suffix('.tmp')
            tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False))
            tmp.replace(path)
            run()
        else:
            check(action in ('count','use','waste'),'Invalid action.')
            run(action,p['food'],p['amount'],p.get('note',''))
        return
    fields=schema[key]
    rid=p.get('record','')
    if rid:
        check(db.execute(f'SELECT 1 FROM {key} WHERE id=?',(rid,)).fetchone(),'Missing row.')
        if key=='inbox' and p.get('action')=='delete':
            check(not organizer.get(db,'SELECT 1 FROM evidence WHERE inbox_id=?',(rid,)),'Dismiss items with a source to keep the record.')
        if key=='transactions':
            check(not organizer.get(db,'SELECT 1 FROM refund_links WHERE purchase=? OR credit=?',(rid,rid)),'Unlink the refund in Money sheet before changing this entry.')
            check(not organizer.get(db,'SELECT 1 FROM evidence_links WHERE transaction_id=?',(rid,)),'Unlink the source in Inbox before changing this entry.')
        if key=='claims':check(p.get('action')!='delete' or organizer.get(db,'SELECT name FROM claims WHERE id=?',(rid,))!=pref.CLAIM,'Keep linked claim history.')
        if key=='transactions':check(not db.execute('SELECT 1 FROM flows WHERE transaction_id=?',(rid,)).fetchone(),'Unlink this purchase in Cash movements first.')
        if key=='transactions': check(not linked(db,rid),'Receipt is managed by the kitchen.')
        if p.get('action')=='delete':
            if key=='tasks':
                check(not db.execute('SELECT 1 FROM cleaning_log WHERE task_id=?',(rid,)).fetchone(),'This task has logged history. Clear First due to retire it.')
            if key=='transactions':
                check(not any(db.execute(f'SELECT 1 FROM {t} WHERE transaction_id=?',(rid,)).fetchone() for t in ('gear','rewards')),'Remove linked records first.')
            db.execute(f'DELETE FROM {key} WHERE id=?',(rid,))
            return
    values={}
    for field,kind in fields.items():
        if key=='transactions' and field=='subcategory' and rid and field not in p:continue
        if key=='daily' and rid and (field in daily.NUTRIENTS or field in daily.RECOVERY or field=='nutrition_status') and field not in p:
            continue
        v=p.get(field,'').strip()
        if not v and (key,field) in organizer.OPTIONS:v=organizer.OPTIONS[key,field][0]
        if field=='id': v=rid or v or 'tx-'+secrets.token_hex(5)
        if required(key,field): check(v,'Missing '+field)
        if v and kind=='date': date.fromisoformat(v)
        if kind=='month': date.fromisoformat(v+'-01')
        if field.endswith('cents'):
            v=money(v) if v else (0 if field=='cents' else None)
            check(v is None or key in ('transactions','balances','accounts') or v>=0,'Use a positive amount.')
        elif kind=='number':
            v=float(v) if v else None
            if v is not None:
                check(math.isfinite(v) and abs(v)<1e10 and (field=='points' or v>=0),'Invalid number.')
                if field in ('steps','water_ml','target_ml','portions','points','quantity','every_days','effort_1_to_10'): check(v.is_integer(),'Enter a whole number.'); v=int(v)
                if field=='weight_kg':weighins.validate(v)
                if field=='every_days': check(1<=v<=36500,'Check interval.')
                if field=='effort_1_to_10': check(1<=v<=10,'Use effort 1 to 10.')
        if field=='transaction_id' and v: check(db.execute('SELECT 1 FROM transactions WHERE id=?',(v,)).fetchone(),'Unknown purchase ID.')
        values[field]=v
    organizer.validate(db,key,values,rid)
    if key=='applications':
        check(values['stage'] in dashboard.STAGES,'Select a stage.')
    if key=='debts':
        check(values['date']<=today(),'Use a reported balance date.')
    if key=='tasks':
        if rid and db.execute('SELECT first_due FROM tasks WHERE id=?',(rid,)).fetchone()[0]:
            values['last_done']=db.execute('SELECT last_done FROM tasks WHERE id=?',(rid,)).fetchone()[0]
        if rid and 'first_due' not in p:
            values['first_due']=db.execute('SELECT first_due FROM tasks WHERE id=?',(rid,)).fetchone()[0]
        if values['first_due']:check(values['every_days'],'Enter an interval for scheduled chores.')
        if values['last_done']:check(values['last_done']<=today(),'Use an actual completion date.')
    if key=='balances':check(values['date']<=today(),'Use a reported balance dated today or earlier.')
    if key=='daily':
        check(values['date']<=today(),'Log today or a past date.')
        check(not db.execute("SELECT 1 FROM daily WHERE date=? AND id!=?",(values['date'],rid or -1)).fetchone(),'Already logged. Edit the existing row.')
    if key=='recipes':check(values['portions'] and values['portions']>0,'Enter a positive portion count.')
    if key=='feedback':check(values['worked'] or values['change'],'Add feedback first.')
    if rid: db.execute(f"UPDATE {key} SET "+','.join(k+'=?' for k in values)+' WHERE id=?',(*values.values(),rid))
    else: db.execute(f"INSERT INTO {key} ({','.join(values)}) VALUES ({','.join('?' for _ in values)})",tuple(values.values()))
def required(k,f):
    if k in organizer.REQUIRED:return f in organizer.REQUIRED[k]
    return f in dict(debts=['account','date','cents'],applications=['employer','role','stage'],balances=['date','cents'],recurring=['name','cents'],recipes=['recipe','portions'],feedback=['recipe','date'],transactions=['date','category','cents'],budgets=['month','category','cents'],bills=['name','due','cents'],rewards=['date','program','points']).get(k,[next(iter(schema[k]))])
def run(*args):
    result=subprocess.run([sys.executable,'kitchen.py',*args],capture_output=True,text=True)
    if result.returncode: raise ValueError('Check stock, units and receipt fields. '+result.stderr.strip().splitlines()[-1])
def form(key):
    return f'<form method=post action="/"><input type=hidden name=token value="{TOKEN}"><input type=hidden name=page value="{key}">'
def selected_month(q):
    month=q.get('month','')
    if month:
        check(len(month)==7 and month[4]=='-' and month[0]!='0','Use YYYY-MM.')
        date.fromisoformat(month+'-01')
    return month

def monthly(db,q):
    current=today()[:7]
    data=dict(**finance.monthly_data(db),current=current,initial=selected_month(q) or current,
              offline=bool(q.get('offline')))
    data.update(day=date.today().day,palette=planning.PALETTE)
    planning.enrich(db,data['months'])
    payload=json.dumps(data).replace('<',r'\u003c')
    return Path('monthly.html').read_text().replace('/*LOCAL_SUMMARY*/',Path('private_monthly.js').read_text() if pref.RULES else '').replace('__EXPENSE_PANEL__',spending.panel('monthly',data['initial'],data['offline'])).replace('__DATA__',payload)

def spending_chart(rows,month):
    if not rows:return ''
    totals={}
    for row in rows:
        name=row['category']
        totals[name]=totals.get(name,0)+row['cents']
    peak=max(1,max(map(abs,totals.values())))
    bars=[]
    for name,n in sorted(totals.items(),key=lambda item:-item[1]):
        colour='used' if n>=0 else 'unplanned'
        bars.append(f'<div class="spendbar"><span>{h(name)}</span><div class="rail"><div class="{colour}" style="background:{planning.colour(name) if n>=0 else "#75808a"};width:{100*abs(n)/peak:.3f}%"></div></div><b>{cash(n)}</b></div>')
    period=month or 'All dates'
    return (f'<article><details open><summary>Net by category · {period} · {cash(sum(totals.values()))}</summary>'
            '<p class="muted">Partial records. Bars compare absolute amounts. Grey indicates net credits or income. Text search below filters only the table.</p>'
            +''.join(bars)+'</details></article>')


def daily_shortcuts(db):
    links=[]
    for offset,label in enumerate(('Today','Yesterday')):
        day=(date.today()-timedelta(days=offset)).isoformat()
        logged=db.execute('SELECT 1 FROM daily WHERE date=?',(day,)).fetchone()
        action='Edit' if logged else 'Log'
        links.append(f'<a href="/?page=daily&amp;day={day}#checkin">{label} · {action}</a>')
    return '<div class="quickday">'+''.join(links)+'</div>'

def records(db,k,q):
    fields=schema[k]
    month=selected_month(q) if k in ('transactions','budgets') else ''
    rid=q.get('edit','')
    day=today()
    if k=='daily' and not rid and not q.get('offline'):
        day=date.fromisoformat(q.get('day',day)).isoformat()
        check(day<=today(),'Choose today or a past day.')
        found=db.execute('SELECT id FROM daily WHERE date=?',(day,)).fetchone()
        if found:rid=str(found[0])
    row=db.execute(f'SELECT * FROM {k} WHERE id=?',(rid,)).fetchone() if rid else None
    if k=='daily' and row:day=row['date']
    out='<p>'+hint.get(k,'')+'</p>'
    if k in ('transactions','budgets') and not q.get('offline'):
        out+=f'<p><a href="/?page=monthly&month={month}">Monthly finances</a> · <a href="/?page={k}">All records</a></p>'
        out+=f'<form><input type=hidden name=page value="{k}"><label>Filter month<input type=month name=month value="{month or today()[:7]}"></label><button>Show month</button></form>'
        if month:out+=f'<h2>{month}</h2>'
    if k=='transactions':
        out+=spending.panel('ledger',month,bool(q.get('offline')))
    if k=='flows' and not q.get('offline'):out+=planning.reconcile_form(db,form)
    if k=='inbox' and not q.get('offline'):return reviewbox.render(db,q,form)
    if k=='tasks':out+=organizer.task_tools(db,q,form)
    if k=='funds':out+=planning.funds(db)
    if k=='templates':out+=supplies.shortcuts(db,q,form)
    if k=='sessions':out+=supplies.plan(db)
    out+=daily.extra(db,k)
    if k=='tasks':out+=dashboard.cleaning(db,date.today(),q.get('offline'),form,'cleaning-page')+dashboard.history(db)
    elif k in routines.SCHEMAS:out+=routines.render(db,k)
    if k=='debts':out+=dashboard.debt_graph(db)
    if k=='applications':out+=dashboard.jobs(db,date.today(),q.get('offline'))
    if k in ('bills','rewards'):out+=overview(db,k)
    if k=='budgets':out+=finance.register_view(db,k)
    if k=='accounts':
        out+='<article><h3>Latest observations across both ledgers</h3>'+organizer.table('Account|Date|Basis|Balance',[(n,r['date'],r['basis'],cash(r['cents'])) for n,r in planning.observations(db).items()])+'</article>'
    if k in ('balances','bills'):
        for title,details in db.execute("SELECT title,details FROM notes WHERE topic='Internal transfer' ORDER BY id DESC LIMIT 3"):
            out+=f'<article><h3>{h(title)}</h3>{h(details)}</article>'
    names={'cents':'Amount (CAD)' if k!='rewards' else 'Redeemed (CAD)','id':'Purchase ID','transaction_id':'Purchase ID','effort_1_to_10':'Effort (1–10)'}
    if k=='daily':
        names.update({field:f'{label} ({unit})' for field,(label,unit) in daily.NUTRIENTS.items()})
        names.update(water_ml='Water (mL)',target_ml='Water goal (mL)')
    for f in fields:
        if f.endswith('_cents'):names[f]=f[:-6].replace('_',' ').capitalize()+' (CAD)'
    if k=='funds':names['cents']='Target (CAD)'
    if k=='assets':names['cents']='Purchase cost (CAD)'
    if k=='daily':names.update(weight_kg='Weight (kg)',hrv_ms='HRV (ms)',rhr='Resting HR (bpm)')
    title=lambda f:names.get(f,f.replace('_',' ').capitalize())
    if not q.get('offline'):
        if k=='daily':
            out+=daily_shortcuts(db)
            out+=f'<form action="/#checkin"><input type=hidden name=page value=daily><label>Check-in date<input type=date name=day value="{day}" max="{today()}" required></label><button>Open day</button></form>'
            out+=f'<article id=checkin><h3>{"Edit" if row else "Log"} · {day}</h3>'+form(k)
        else:
            out+='<article><h3>'+('Edit entry' if row else 'New entry')+'</h3>'+form(k)
        if month:out+=f'<input type=hidden name=filter_month value="{month}">'
        if k in ('transactions','budgets'):
            cats=db.execute('SELECT category FROM budgets UNION SELECT category FROM transactions ORDER BY category')
            out+='<datalist id=categories>'+''.join(f'<option value="{h(c[0])}"></option>' for c in cats)+'</datalist>'
        if 'account' in fields:
            aliases={r[0] for r in db.execute("SELECT account FROM accounts UNION SELECT account FROM transactions UNION SELECT account FROM flows") if r[0]} | {pref.PRIMARY,*pref.CONFIG.get('aliases',[])}
            out+='<datalist id=accountNames>'+''.join('<option value="'+h(a)+'"></option>' for a in sorted(aliases))+'</datalist>'
        if row:out+=f'<input type=hidden name=record value="{h(rid)}">'
        if k=='debts':
            out+='<datalist id=debtNames>'+''.join(f'<option value="{h(r[0])}"></option>' for r in db.execute('SELECT DISTINCT account FROM debts'))+'</datalist>'
        order=['weight_kg']+[f for f in fields if f!='weight_kg'] if k=='daily' else fields
        for f in order:
            t=fields[f]
            val=row[f] if row else {'date':day if not month or today().startswith(month) else '', 'month':month or today()[:7]}.get(f,'')
            if (k,f) in organizer.OPTIONS:
                if k=='daily' and row:val=daily.status(row,today())
                out+=organizer.select(f,organizer.OPTIONS[k,f],val)
                continue
            if k=='applications' and f=='stage':
                out+='<label>Stage<select name=stage>'+''.join('<option'+(' selected' if val==v else '')+'>'+v+'</option>' for v in dashboard.STAGES)+'</select></label>'
                continue
            if k=='tasks' and f=='last_done' and row and row['first_due']:
                out+=f'<input type=hidden name=last_done value="{h(val)}">'
                continue
            if f.endswith('cents') and row and val is not None:val=f'{val/100:.2f}'
            if f in ('ingredients','method','worked','change','next_time'):
                out+=f'<label style="flex-basis:100%">{title(f)}<textarea name="{f}" rows=4>{h(val)}</textarea></label>'
                continue
            extra='list=recipeNames' if k=='feedback' and f=='recipe' else ''
            if k=='debts' and f=='account':extra='list=debtNames'
            if k=='transactions' and f=='subcategory':
                extra='placeholder="Optional · auto if blank" list=spendSubcategories'
                tags={r[0] for r in db.execute("SELECT DISTINCT subcategory FROM transactions WHERE subcategory!=''")}
                out+='<datalist id=spendSubcategories>'+''.join(f'<option value="{h(t)}"></option>' for t in sorted(tags))+'</datalist>'
            if f=='category' and k in ('transactions','budgets'):extra='list=categories'
            if k=='daily' and f=='date':
                out+=f'<input type=hidden name=date value="{day}">'
                continue
            if f in ('account','destination') and k in ('transactions','accounts','flows','claims'):
                extra='list=accountNames'
            if f=='weight_kg':
                extra='inputmode="decimal" autocomplete="off"'
                if k=='daily':out+=f'<input type=hidden name=weight_saved value="{h(val)}">'
            if k=='daily' and f=='target_ml': extra='placeholder="'+str(daily.goal(db,day) or 'Optional')+'"'
            out+=f'<label>{title(f)}<input {extra} type={t} name="{f}" value="{h(val)}" '+('step=any ' if t=='number' else '')+('required ' if required(k,f) else '')+('readonly ' if row and f=='id' else '')+'></label>'
            if k=='daily' and f=='water_ml':
                out+=daily.water_buttons(day,row['water_ml'] if row else None)
        out+='<button>Save entry</button>' 
        cancel='/' if k=='daily' else f'/?page={k}&month={month}'
        if row:out+=f'<a href="{cancel}">Cancel</a><button class=remove name=action value=delete formnovalidate onclick="return confirm(\'Delete this entry?\')">Delete</button>'
        out+='</form></article>'
    entries=ledger(db,k,q,fields,title,month)
    if q.get('ledger_only'):return entries
    return out+('<div id=day-ledger>'+entries+'</div>' if k=='daily' else entries)

def ledger(db,k,q,fields,title,month):
    out=''
    if month:
        field='month' if k=='budgets' else 'substr(date,1,7)'
        order='category' if k=='budgets' else 'date DESC,rowid DESC'
        rows=db.execute(f'SELECT * FROM {k} WHERE {field}=? ORDER BY {order}',(month,)).fetchall()
    else:
        order='date DESC,rowid DESC' if k in ('transactions','balances','daily','training','accounts','flows','sessions','debts') else 'rowid DESC'
        rows=db.execute(f'SELECT * FROM {k} ORDER BY {order}').fetchall()
    if k=='transactions':
        out+=spending_chart(rows,month)+'<h3>Transactions · newest first</h3>'
    if not rows:return out+'<p>No entries yet.</p>'
    out+='<input type=search placeholder="Filter entries" oninput="for(let r of this.nextElementSibling.querySelectorAll(\'tbody tr\'))r.hidden=!r.textContent.toLowerCase().includes(this.value.toLowerCase())"><div class=scroll><table><thead><tr><th></th>'+''.join('<th>'+title(f)+'</th>' for f in fields)+'</tr></thead><tbody>'
    for r in rows:
        if k=='transactions':
            r=dict(r)
            r['subcategory']=spending.subcategory(r['category'],r['description'],r['account'],r['subcategory'])
        if k=='transactions' and not q.get('offline') and organizer.get(db,'SELECT 1 FROM refund_links WHERE credit=? OR purchase=?',(r['id'],r['id'])):
            link=f'<a href="/?page=worksheet&month={r["date"][:7]}">Refund pair</a>'
        elif k=='transactions' and not q.get('offline') and (entry:=organizer.get(db,'SELECT e.inbox_id FROM evidence_links l JOIN evidence e ON e.ref=l.ref WHERE transaction_id=?',(r['id'],))):
            link=f'<a href="/?page=inbox&edit={entry}">Linked</a>'
        else:link='Receipt' if k=='transactions' and linked(db,r['id']) else '' if q.get('offline') else '<a href="/?'+h(urlencode(dict(page=k,edit=r['id'],month=month)))+'">Edit</a>'
        marker=f' style="border-left:5px solid {planning.colour(r["category"])}"' if k in ('transactions','budgets') else ''
        out+='<tr'+marker+'><td>'+link+'</td>'+''.join('<td>'+(organizer.cash(r[f]) if f.endswith('cents') else h(daily.status(r,today()) if k=='daily' and f=='nutrition_status' else r[f]))+'</td>' for f in fields)+'</tr>'
    return out+'</tbody></table></div>'
def overview(db,k,offline=False):
    s=finance.summary(db)
    out=reviews.dashboard(db,offline) if k=='home' else finance.register_view(db,k)
    if finance.PAY_DATES and k in ('home','transactions','budgets'):
        dates=finance.PAY_DATES
        upcoming=next((d for d in dates if d>=date.today()),None)
        label=upcoming.strftime('%a, %b %d, %Y') if upcoming else 'Schedule complete'
        items=''.join(f"<li>{d:%A, %B %d}</li>" for d in dates)
        out+=f"""<article><h3>{h(pref.CONFIG.get('pay_label','Pay schedule'))}</h3>
        <p>Next listed pay date · {label}</p>
        <details><summary>All pay dates</summary>
        <ol>{items}</ol>Schedule only. No income is assumed or posted.</details></article>"""
    if k in ('transactions','budgets'):
        out+=f"""<article><h3>{s['month']} · Recorded net spending</h3>{cash(s['spent_cents']) if any(r['logged'] for r in s['categories']) else 'No entries'} · Partial records. See Monthly finances for limits and charts.</article>"""
    if k=='bills':
        out+='<article><h3>Overdue or due within 30 days</h3>'+(''.join(f"<p>{b['due']} · {h(b['name'])} · {cash(b['cents'])}</p>" for b in s['upcoming']) or 'No additional dated reminders. See Recurring for estimates.')+'</article>'
    if k=='rewards':out+=''.join(f'<p>{h(name)} · {points:,} points</p>' for name,points in s['points'].items())
    return out
def kitchen(q):
    foods=read('nutrition')['foods']
    opts=''.join(f'<option value="{h(k)}">{h(f["name"])} ({h(f["unit"])})</option>' for k,f in foods.items())
    out='<p><a href="Kitchen.html" target="_blank">Open searchable stock, restock and nutrition tables ↗</a></p>'
    if q.get('offline'):return out
    if not foods:return out+'<p>Register your first item in Products &amp; labels before logging stock.</p>'
    key=q.get('food') or next(iter(foods))
    if key not in foods:key=next(iter(foods))
    label=foods[key]['label'] or dict(serving=100,unit=foods[key]['unit'],source='User label')
    cart=read('cart')
    costs={line['id']:line for line in cart['lines']}
    delivery=''
    for food,f in foods.items():
        item=costs.get(food,dict(packs=0,line_cents=0))
        delivery+=f"""<tr><td>{h(f['name'])}</td><td><input aria-label="Packs" type=number min=0 name="packs_{h(food)}" value="{item['packs']}"></td>
        <td><input aria-label="Line total" type=number step=.01 min=0 name="cost_{h(food)}" value="{item['line_cents']/100:.2f}"></td>
        <td><input aria-label="Quantity" type=number step=any min=0 name="qty_{h(food)}" placeholder="{f['pack']} × packs"> {h(f['unit'])}</td></tr>"""
    oid=cart['id'] if not any(e['type']=='receipt' and e['id']==cart['id'] for e in read('inventory')['events']) else 'shop-'+today()+'-'+secrets.token_hex(2)
    return out+f'''<article><h3>Update stock</h3>{form("kitchen")}<label>Food and unit<select name=food>{opts}</select></label><label>Change<select name=action><option value=count>Count · replace balance</option><option value=use>Use · subtract</option><option value=waste>Waste · subtract</option></select></label><label>Quantity<input name=amount type=number step=any min=0 required></label><label>Note<input name=note></label><button>Save stock</button></form></article>
    <article><details><summary>Receive a delivery</summary><p>Start from the original cart. Set missing items to zero packs. Enter line totals in dollars and actual total quantity for variable weights. Blank quantities use pack size × packs. Enter the final CAD charge after tax, fees and redemptions. Saving adds stock and one expense.</p>
    {form("kitchen")}<input type=hidden name=action value=receive><label>Order ID<input name=order_id value="{h(oid)}" required></label><label>Delivery date<input type=date name=date value="{today()}" required></label><label>Store<input name=store value="{h(cart['store'])}" required></label>
    <div class=scroll style="width:100%;max-height:55vh"><table><thead><tr><th>Food</th><th>Packs</th><th>Line CAD</th><th>Total quantity</th></tr></thead><tbody>{delivery}</tbody></table></div>
    <label><input style="display:inline;width:auto" type=checkbox name=confirmed value=yes required> I checked delivery and prices</label><label>Paid (CAD)<input type=number name=paid step=.01 min=0 required></label><button>Record delivery</button></form></details></article>
    <article><h3>Nutrition label</h3><form><input type=hidden name=page value=kitchen><select name=food>{opts.replace('value="'+h(key)+'"','value="'+h(key)+'" selected')}</select><button>Load label</button></form>
    <p>Editing {h(foods[key]["name"])}. Keep serving units consistent. Use source “User label” for verified packages. Omit unknown nutrients.</p>
    {form("kitchen")}<input type=hidden name=food value="{h(key)}"><input type=hidden name=action value=label><textarea name=label rows=10>{h(json.dumps(label,indent=2,ensure_ascii=False))}</textarea><button>Save label</button></form></article>'''
def content(db,k,q):
    offline=q.get('offline')
    if k=='worksheet':return bookgrid.render(sys.modules[__name__],db,q)
    if k=='evidence':return intake.panel(db,offline,form)
    if k=='preferences':return organizer.preferences(db,offline,form)
    if k=='backups':return organizer.history(db,offline,form)
    if k=='outlook':return planning.calendar_view(db,q)
    if k=='wealth':return planning.wealth(db)
    if k=='insights':return daily.insights(db)
    if k=='batches':return supplies.portions(db,q,form)
    if k in ('products','receipts','stock','shopping'):
        foods,events=supplies.load()
        if k=='products':return supplies.catalogue(foods,q,form)
        if k=='receipts':return supplies.receive(foods,events,q,form)
        if k=='stock':return supplies.stock_view(foods,events,q,form)
        return supplies.shopping(db,foods,events)
    if k=='monthly':return monthly(db,q)
    if k=='history':
        rows=db.execute('SELECT date,account,name,category,cents,expense FROM bank_history ORDER BY date DESC')
        return """<p>Selected activity from available exports. Positive amounts are outflows. Income and credits are negative. Rows marked Yes were also imported to Spending. Never add the two totals.</p>
        <input type=search placeholder="Filter by month, merchant or account" oninput="for(let r of this.nextElementSibling.querySelectorAll('tbody tr'))r.hidden=!r.textContent.toLowerCase().includes(this.value.toLowerCase())"><div class=scroll><table><thead><tr><th>Date</th><th>Account</th><th>Item</th><th>Category</th><th>CAD</th><th>In Spending at import</th></tr></thead><tbody>"""+''.join('<tr>'+''.join('<td>'+h(v)+'</td>' for v in [*r[:4],cash(r[4]),'Yes' if r[5] else 'No'])+'</tr>' for r in rows)+'</tbody></table></div>' 
    if k in ('home','depletion'):
        cart=read('cart')
        rows=dashboard.coverage(read('nutrition')['foods'],read('inventory')['events'],cart)
        now=date.today()
        offline=q.get('offline')
        if k=='depletion':return dashboard.stock_view(rows,now)
        top=organizer.today_panel(db,offline,form)
        if not offline:top+=daily_shortcuts(db)
        top+=dashboard.cleaning(db,now,offline,form)
        def fold(title,body):
            return '<details class=panel><summary>'+title+'</summary>'+body+'</details>'
        pending=not linked(db,cart['id'])
        info='No active cart' if not cart['lines'] else 'Cart estimate · '+cash(sum(i['line_cents'] for i in cart['lines'])) if pending else 'Original order received'
        return top+daily.trends(db,offline)+fold('Weekly scorecard & daily totals',dashboard.score(db,now,rows,offline)+daily.recap(db))+fold('Until payday & review checklists',dashboard.allowance(db,now)+overview(db,k,offline))+fold('Training, applications & gear',dashboard.jobs(db,now,offline)+supplies.plan(db)+''.join(routines.render(db,key) for key in routines.SCHEMAS if key!='tasks'))+fold('Kitchen plan',info)
    if k=='kitchen':return '<p>For a shop with both groceries and household supplies, use '+dashboard.link('receipts','Mixed receipts',offline)+'.</p>'+kitchen(q)
    if k=='meals':
        return supplies.plan(db)+('' if q.get('offline') else 'Portions per meal &nbsp; '+ ' · '.join(f'<a href="/?page=meals&days={n}">{n}</a>' for n in range(1,8)))+meals.render(int(q.get('days',7)))
    return records(db,k,q)
def page(db,q):
    offline=q.get('offline')
    k=q.get('page','home')
    nav=organizer.nav(titles,k,offline)
    body=''.join(f'<section id="{t}"><h1>{titles[t]}</h1>'+content(db,t,q)+'</section>' for t in (list(titles) if offline else [k]))
    footer='Read-only snapshot · Run Start.command to edit' if offline else f'<form action="/export"><label>Excel year<input name=year type=number min=1000 max=9999 value={today()[:4]}></label><button>Export finances</button></form>'
    if offline or k in ('home','monthly','transactions'):body+=spending.script(db)
    if k in ('home','daily') and not offline:body+='<script>'+Path('water.js').read_text()+'</script>'
    if pref.CONFIG.get('demo'):
        body='<p class="flag">Fictional demonstration household · sample records only</p>'+body
    if k in ('home','monthly','transactions') and not offline:
        body='<nav class="quickday"><a href="/?page=worksheet">Money sheet</a><a href="/?page=evidence">Mail &amp; imports</a></nav>'+body
    return f'''<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Household · {titles[k]}</title><style>{Path('home.css').read_text()}</style><body><aside><b>Household</b><nav>{nav}</nav><details class=exports><summary>Exports &amp; access</summary>{footer}</details></aside><main><small>HOME &nbsp; / &nbsp; {today()} &nbsp; · &nbsp; CAD</small>{'<p role=status>Saved successfully.</p>' if q.get('saved') else ''}{body}</main></body></html>'''
def snapshot(db):
    safeguards.atomic('Household.html',page(db,{'offline':True}).encode())
    body=''.join('<section><h1>'+titles[k]+'</h1>'+content(db,k,dict(offline=True))+'</section>'
                 for k in ('worksheet','monthly','outlook','accounts','flows','claims','funds','wealth','debts','balances','bills','recurring','budgets','history','transactions','rewards'))
    body+=spending.script(db)
    safeguards.atomic('Finance.html',f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Household finances</title><style>{Path('home.css').read_text()}main{{margin:auto}}.scroll{{max-height:60vh}}</style><main>Read-only · {today()} · CAD · Use Start.command to edit.{body}</main></html>""".encode())
class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)
    def respond(self,data,mime='text/html; charset=utf-8',status=200,filename=None):
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','no-referrer')
        if filename:self.send_header('Content-Disposition','attachment; filename='+filename)
        self.end_headers()
        self.wfile.write(data if isinstance(data,bytes) else data.encode())
    def handle_request(self,post=False):
        if self.headers.get('Host')!=self.server.address:return self.send_error(403)
        if hasattr(self.server,'pairing') and not self.server.pairing.allow(self,post):return
        u=urlsplit(self.path)
        db=self.server.db
        try:
            if post:
                n=int(self.headers['Content-Length'])
                check(0<n<=6400000,'Invalid request length.')
                raw=self.rfile.read(n).decode()
                p={k:v[-1] for k,v in parse_qs(raw).items()}
                check(n<=200000 or p.get('page')=='worksheet','Too large.')
                if p.get('page') in ('daily','inbox'):
                    p={k:v[-1] for k,v in parse_qs(raw,keep_blank_values=True).items()}
                if p.get('token')!=TOKEN:return self.send_error(403)
                redirect=dict(page=p['page'],saved=1,food=p.get('food',''))
                if p['page']=='daily' and p.get('date') and p.get('action')!='delete':
                    redirect['day']=p['date']
                    if p.get('action')=='weigh':redirect=dict(page='home',saved=1)
                if p.get('filter_month') and p['page'] in ('transactions','budgets'):
                    redirect['month']=(p.get('month') or p.get('date') or p['filter_month'])[:7]
                    selected_month(redirect)
                if p['page']=='worksheet':
                    redirect['month']=bookgrid.month_ok(p['month'])
                    if p.get('action')=='review':
                        return self.respond('<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Review changes</title><style>'+Path('home.css').read_text()+'</style><main style="margin:auto">'+bookgrid.preview(sys.modules[__name__],db,p)+'</main>')
                if p['page']=='inbox' and p.get('action')=='preview':
                    return self.respond(page(db,{'page':'inbox','capture':p['capture']}))
                with db:update(db,p,'Paired phone' if hasattr(self.server,'pairing') else 'Local editor')
                safeguards.committed()
                if p['page']=='daily' and p.get('action')=='water':
                    row=db.execute('SELECT id,water_ml FROM daily WHERE date=?',(p['date'],)).fetchone()
                    result=dict(record=row[0],ml=int(row[1]),recap=daily.recap(db))
                    if p.get('origin_view')=='home':result['trends']=daily.trends(db,False)
                    else:result['ledger']=records(db,'daily',{'day':p['date'],'ledger_only':True})
                    try:snapshot(db)
                    except OSError:result['warning']='Refresh the read-only reports later.'
                    return self.respond(json.dumps(result),'application/json; charset=utf-8')
                snapshot(db)
                self.send_response(303)
                self.send_header('Location','/?'+urlencode(redirect)+('#chores' if p['page']=='home' else ''))
                self.end_headers()
                return
            safeguards.rotation(db)
            q={k:v[-1] for k,v in parse_qs(u.query).items()}
            if u.path=='/Kitchen.html':return self.respond(Path('Kitchen.html').read_bytes())
            if u.path=='/export':
                year=q['year']
                return self.respond(finance.export(db,year),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',filename=f'Household-{year}.xlsx')
            if u.path!='/':return self.send_error(404)
            if pref.WEATHER and q.get('page','home')=='home' and getattr(self.server,'live_forecast',False):
                toronto_weather.refresh()
            self.respond(page(db,q))
        except (KeyError,ValueError,TypeError,OSError,InvalidOperation,sqlite3.Error,OverflowError,AssertionError) as e:
            self.respond('<h2>Check your entry</h2><p>'+h(e)+'</p>Use Back to review your form. Check the ledger before retrying.',status=400)
    def do_GET(self):self.handle_request()
    def do_POST(self):self.handle_request(True)
if __name__=='__main__':
    import time
    os.environ['TZ']=pref.TIMEZONE
    time.tzset()
    os.umask(0o077)
    db=connect()
    run()
    if pref.WEATHER and '--snapshot' not in sys.argv:toronto_weather.refresh()
    snapshot(db)
    if '--phone' in sys.argv:
        import phone
        phone.run(sys.modules[__name__],db)
    elif '--snapshot' not in sys.argv:
        with HTTPServer(('127.0.0.1',0),Handler) as server:
            server.live_forecast=True
            server.db=db
            server.address='127.0.0.1:'+str(server.server_port)
            url='http://'+server.address+'/'
            print('Household is open at',url,' • Control-C to stop.')
            webbrowser.open(url)
            try:server.serve_forever()
            except KeyboardInterrupt:pass
    db.close()
