"""Page catalogue, migrations and input rules for household planning."""
from datetime import date,timedelta
from html import escape
import calendar,json,re
from pathlib import Path
import preferences as pref
import daily, dashboard, finance, safeguards, weighins, toronto_weather

def h(s):return escape(str(s if s is not None else ''))
def check(ok,msg):
    if not ok:raise ValueError(msg)
def cash(v):return '—' if v is None else f'${v/100:,.2f}'
def get(db,q,args=()):
    r=db.execute(q,args).fetchone()
    return r[0] if r else None
def select(key,options,value='',label=None):
    return f'<label>{h(label or key.replace("_"," ").capitalize())}<select name="{key}">'+''.join(f'<option {"selected" if str(s)==str(value) else ""}>{h(s)}</option>' for s in options)+'</select></label>'
def table(headers,rows):
    return '<div class=scroll><table><thead><tr>'+''.join('<th>'+h(s)+'</th>' for s in headers.split('|'))+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+h(v)+'</td>' for v in r)+'</tr>' for r in rows)+'</tbody></table></div>'

MODES={'Normal':'Review today’s essentials and the next seven days.',
       'Temporary accommodation':'Pantry counts and home cleaning are paused until move-in. Keep personal laundry and bottles on track.',
       'Moving':'Focus on deadlines, essentials and portable meals. Pantry counts and routine chores are paused.',
       'Busy':'Pick one short reset. Capture the rest for weekly review.',
       'Travel':'Skip home chores and stock checks. Review payments, documents and tomorrow’s schedule.',
       'Race week':'Prioritize training kit, bottles and familiar meal choices.',
       'Recovery':'Keep the review short. Check meals, fluid logs and essential tasks.'}
GROUPS={'Today':'home inbox evidence preferences','Money':'monthly worksheet transactions outlook accounts flows claims funds wealth debts budgets balances bills recurring history rewards',
'Kitchen':'products receipts stock shopping batches kitchen depletion meals recipes feedback',
'Health':'daily insights templates training sessions','Life admin':'tasks assets documents applications gear notes backups'}
TITLES=dict(inbox='Inbox',preferences='Household mode',outlook='Cash calendar',accounts='Account balances',flows='Cash movements',claims='Reimbursements',funds='Savings & reserves',wealth='Net worth & scenarios',products='Products & labels',receipts='Mixed receipts',stock='Lots & supplies',shopping='Shopping & prices',batches='Prepared meals',insights='Health trends',templates='Meal shortcuts',sessions='Training plan',assets='Equipment & maintenance',documents='Documents & renewals',backups='History & backups')
SCHEMAS={}
REQUIRED={}
HINTS={}
OPTIONS={}
def define(key,fields,required,hint,**options):
    SCHEMAS[key]={k:('date' if k in ('date','due','renew','warranty','deposited','follow_up','last_service','purchased') else 'number' if k.endswith(('_cents','_km','_g','_mg','_minutes','_years')) or k in ('kcal','cents') else 'text') for k in fields.split()}
    REQUIRED[key]=required.split()
    HINTS[key]=hint
    OPTIONS.update({(key,k):opts for k,opts in options.items()})
define('accounts','account date kind cents floor_cents basis notes','account date kind cents basis','Enter a closing observation after cleared items. Match aliases exactly. Use your primary alias for the Chequing ledger. Never enter card or account numbers.',kind=['Chequing','Savings','Investment','Other asset'],basis=['Confirmed','Estimate'])
define('flows','name account date kind cents destination category status transaction_id notes','name account date kind cents status','Cash calendar only. Enter positive amounts and match account names. A transfer credits its destination once. Link a Spending purchase ID to reconcile a purchase. Record purchases once in Spending or Receipts. Dates on open items are estimates.',kind=['Payment','Income','Transfer'],status=['Planned','Pending','Cleared','Reconciled','Cancelled'])
define('claims','name cents stage follow_up deposited account notes','name cents stage','Only confirmed deposits affect the cash calendar. Enter the bank date and account then. Never enter the same deposit in Cash movements.',stage=['Incurred','Submitted','Approved','Issued','Deposited','Reconciled'])
define('funds','name kind cents saved_cents due notes','name cents saved_cents due','Target and current amount set aside. Virtual allocations within your balances. No payment or second budget charge.',kind=['Annual reserve','Savings goal','Emergency'])
define('templates','name session kcal protein_g carbs_g fat_g fibre_g sodium_mg sugars_g notes','name kcal','Per serving from your diary. Use once per meal. Leave unknown values blank. Daily totals can replace these additions.',session=['Any','Easy','Long','Hard','Rest','Race'])
define('sessions','date activity session duration_minutes notes','date activity session','Planned coach sessions inform meal suggestions. Log completed sessions separately in Training.',session=['Easy','Long','Hard','Rest','Race'])
define('assets','item model location purchased cents warranty last_service due distance_km service_km life_years manual supplies notes','item','Track safety checks, filters, bikes, shoes and warranties. Enter cumulative distance and the next service threshold in km. Use file references only.')
define('documents','name renew due reference notes','name due','Use Due for expiry and Renew for an earlier action. Store a short reference or file location only. Never enter identity numbers or passwords.')
define('inbox','item kind due amount_cents category status notes','item kind status','Review suggestions before posting. Editing a suggestion never spends money. Resolve non-expenses after completing them.',kind=['Task','Expense','Stock','Appointment','Replacement','Receipt','Note'],status=['Open','Done','Dismissed'])
OPTIONS['daily','nutrition_status']=['In progress','Complete','Incomplete','No data']
OPTIONS['tasks','schedule']=['Fixed','From completion']
OPTIONS['tasks','priority']=['Routine','Essential']
OPTIONS['training','entry_type']=['Completed','Planned']
def init(db):
    safeguards.init(db)
    for key,fields in SCHEMAS.items():
        cols=', '.join(k+(' INTEGER' if k.endswith('cents') else ' REAL' if t=='number' else ' TEXT') for k,t in fields.items())
        db.execute(f'CREATE TABLE IF NOT EXISTS {key}(id INTEGER PRIMARY KEY AUTOINCREMENT,{cols})')
    for t,fs in {'tasks':{'minutes':'REAL','supplies':'TEXT','schedule':'TEXT','priority':'TEXT','snooze':'TEXT'},'training':{'entry_type':"TEXT DEFAULT 'Completed'"}}.items():
        for k,v in fs.items():
            if k not in {r[1] for r in db.execute(f'PRAGMA table_info({t})')}:db.execute(f'ALTER TABLE {t} ADD COLUMN {k} {v}')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS account_day ON accounts(account COLLATE NOCASE,date)')
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS linked_cash ON flows(transaction_id) WHERE transaction_id!=''")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS claim_name ON claims(name COLLATE NOCASE)")
    db.execute('CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, mode TEXT, until_day TEXT, pantry INTEGER)')
    db.execute('CREATE TABLE IF NOT EXISTS prepared(id INTEGER PRIMARY KEY, title TEXT, cooked TEXT, fridge INTEGER, freezer INTEGER, best TEXT, nutrients TEXT, cost INTEGER, ingredients TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS portions(id INTEGER PRIMARY KEY, batch INTEGER, date TEXT, action TEXT, qty REAL, title TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS receipt_parts(id TEXT, part TEXT, PRIMARY KEY(id,part))')
    if not get(db,'SELECT id FROM settings'):
        moving=get(db,"SELECT id FROM notes WHERE title LIKE 'Pantry inventory on hold%'")
        db.execute('INSERT INTO settings VALUES (1,?,?,?)',('Temporary accommodation' if moving else 'Normal','',int(bool(moving))))
        if pref.legacy(db):
            seed(db)

def seed(db):
    if pref.RULES:pref.RULES.legacy_entries(db)
    name=pref.CONFIG.get('pay_name')
    if name and get(db,"SELECT 1 FROM recurring WHERE name=? AND status='Income estimate'",(name,)):
        for payday in pref.ACTIVE_PAY:
            db.execute("""INSERT INTO flows(name,account,date,kind,cents,status,notes)
                SELECT name,?,?,'Income',cents,'Planned','Excluded until cleared.' FROM recurring WHERE name=?""",
                (pref.PRIMARY,str(payday),name))
    claim=get(db,"SELECT cents FROM recurring WHERE name=? AND status='Pending'",(pref.CLAIM,))
    if claim:db.execute("INSERT INTO claims(name,cents,stage,notes) VALUES (?,?,'Issued','Awaiting bank confirmation. Excluded from cash.')",(pref.CLAIM,claim))

def settings(db):
    r=db.execute('SELECT * FROM settings').fetchone()
    return ('Normal' if r['until_day'] and r['until_day']<str(date.today()) else r['mode']),bool(r['pantry'])
def paused(mode,area,priority=''):
    if priority=='Essential':return False
    if mode in ('Travel','Moving'):return True
    if mode in ('Temporary accommodation','Race week'):return area!='Training laundry'
    if mode in ('Busy','Recovery'):return area not in ('Training laundry','Kitchen reset')
    return False

def validate(db,k,v,rid):
    for (t,f),opts in OPTIONS.items():
        if t==k and f in v:check(v[f] in opts,'Choose a valid '+f)
    if k=='accounts':
        check(v['date']<=str(date.today()),'Use an observed date.')
        check(v['account'].lower()!=pref.PRIMARY.lower() or v['account']==pref.PRIMARY,'Match the primary account spelling.')
        if v['account']==pref.PRIMARY:
            check(v['kind']=='Chequing','Use Chequing for the primary account.')
            check(not get(db,'SELECT 1 FROM balances WHERE date=?',(v['date'],)),'A primary account observation already exists. Edit it in Chequing.')
    if k=='balances':
        check(not get(db,"SELECT 1 FROM accounts WHERE account=? AND date=?",(pref.PRIMARY,v['date'])),'A primary account observation already exists in Account balances.')
    if k=='flows':
        if rid:
            old=get(db,'SELECT transaction_id FROM flows WHERE id=?',(rid,))
            if old:check(v['transaction_id']==old,'Keep the payment link. Use history to undo a mistaken settlement.')
        check(v['cents']>0,'Use a positive movement.')
        check(bool(v['destination'])==(v['kind']=='Transfer') and v['destination'].casefold()!=v['account'].casefold(),'Enter a different destination for transfers only.')
        if v['status'] in ('Cleared','Reconciled'):check(v['date']<=str(date.today()),'Cannot clear a future entry.')
        if v['transaction_id']:
            tx=db.execute('SELECT * FROM transactions WHERE id=?',(v['transaction_id'],)).fetchone()
            check(tx and v['kind']=='Payment' and tx['cents']==v['cents'] and tx['category']==v['category'] and (not tx['account'] or tx['account']==v['account']),'Match expense amount and category.')
            check(v['status'] in ('Cleared','Reconciled'),'Clear a linked expense first.')
    if k=='claims':
        paid=v['stage'] in ('Deposited','Reconciled')
        check((paid and v['account'] and v['deposited'] and v['deposited']<=str(date.today())) or (not paid and not v['deposited']),'Use a confirmed bank date and account for deposits only.')
        if rid and get(db,'SELECT name FROM claims WHERE id=?',(rid,))==pref.CLAIM:
            check(v['name']==pref.CLAIM,'Keep the linked claim name.')
            db.execute("UPDATE recurring SET cents=?,status=? WHERE name=?",(v['cents'],v['stage'] if paid else 'Pending',v['name']))
    if k=='tasks':
        if v.get('first_due') and v.get('every_days'):
            date.fromisoformat(v['first_due'])+timedelta(days=v['every_days'])
        if v['minutes'] is not None:check(v['minutes']>=1,'Check task minutes.')
    if k=='daily':
        has=any(v.get(f,get(db,'SELECT '+f+' FROM daily WHERE id=?',(rid,))) is not None for f in daily.NUTRIENTS)
        if not has:v['nutrition_status']='No data'
        elif v.get('nutrition_status')=='No data':v['nutrition_status']='In progress'
    if k=='assets' and v['life_years'] is not None:
        check(0<v['life_years']<=200,'Check useful life in years.')
        if v['purchased']:date.fromisoformat(v['purchased'])+timedelta(days=round(365.2425*v['life_years']))
    if k=='training' and v['date']>str(date.today()):v['entry_type']='Planned'
    if k=='daily' and v.get('sleep_hours') is not None:check(v['sleep_hours']<=24,'Check daily sleep hours.')
    if k=='documents':check(not re.search(r'\d{6,}',v['reference']),'Use a short file reference only.')

def nav(titles,k,offline):
    out=''
    for title,keys in GROUPS.items():
        links=''.join('<a class="'+('active' if t==k and not offline else '')+'" href="'+(('#' if offline else '/?page=')+t)+'">'+h(titles[t])+'</a>' for t in keys.split())
        out+='<details '+('open' if k in keys.split() and not offline else '')+'><summary>'+title+'</summary>'+links+'</details>'
    return out

def agenda(db,today):
    items=[]
    until=str(today+timedelta(days=30))
    for page,field,title in [('bills','due','name'),('documents','renew','name'),('documents','due','name'),('assets','due','item'),('assets','warranty','item'),('gear','next_service','item'),('funds','due','name'),('claims','follow_up','name'),('inbox','due','item'),('sessions','date','activity'),('prepared','best','title'),('applications','interview','employer'),('applications','deadline','employer'),('applications','follow_up','employer')]:
        for r in db.execute(f"SELECT * FROM {page} WHERE {field}!='' AND {field}<=?",(until,)):
            if page=='claims' and r['stage'] in ('Reconciled','Deposited'):continue
            if page=='sessions' and r['date']<str(today):continue
            if page=='prepared' and not r['fridge']+r['freezer']:continue
            if page=='inbox' and r['status']!='Open':continue
            if page=='applications' and (r['stage'] in dashboard.CLOSED or field=='deadline' and r['stage'] in ('Applied','Interview','Offer')):continue
            items.append((r[field],page if page!='prepared' else 'batches',str(r[title])+' · '+field.replace('_',' ')))
    for r in db.execute("SELECT * FROM assets WHERE purchased!='' AND life_years>0"):
        target=date.fromisoformat(r['purchased'])+timedelta(days=round(365.2425*r['life_years']))
        if str(target)<=until:items.append((str(target),'assets',r['item']+' · estimated replacement review'))
    for r in db.execute('SELECT * FROM assets WHERE distance_km>=service_km'):
        items.append((str(today),'assets',r['item']+' · distance threshold reached'))
    for r in db.execute("SELECT * FROM flows WHERE status IN ('Planned','Pending') AND date<=?",(until,)):
        if not any(d==r['date'] and k=='bills' and r['name'].lower() in v.lower() for d,k,v in items):
            items.append((r['date'],'flows',r['name']+' · '+r['status']))
    return sorted(items)

def today_panel(db,offline,form):
    import planning,supplies,spending,record_review
    now=date.today();day=str(now)
    mode,hold=settings(db)
    link=lambda k,title:dashboard.link(k,title,offline)
    r=db.execute('SELECT * FROM daily WHERE date=?',(day,)).fetchone()
    count=get(db,"SELECT count(*) FROM inbox WHERE status='Open'")
    out=f'<article class=atglance><div class=habithead><h2>{now:%A, %B %d}</h2>'+link('preferences',mode)+'</div>'+(toronto_weather.panel() if pref.WEATHER else '')+'<p>'+MODES[mode]+'</p>'
    if not offline:
        out+='<div class=actions>'+''.join(link(k,'+ '+label) for k,label in [('templates','Meal'),('transactions','Expense'),('inbox','Task'),('receipts','Receipt')])+'</div>'
    status=daily.status(r,day)
    def value(k):return daily.fmt(r[k] if r else None)
    tile,quick=weighins.quick(db,now,r,offline,form)
    out+=f'<div class=score><div>{link("daily","Steps")}<b>{value("steps")}{pref.STEP_LABEL}</b></div><div>{link("daily","Water")}<b data-water-total>{value("water_ml")} mL</b></div><div>{link("insights",status)}<b>{value("kcal")} kcal</b></div>{tile}</div>'+quick
    if not offline:out+=form('daily')+daily.water_buttons(day,r['water_ml'] if r else None)+'</form>'
    out+='<p>7:35 pm · '+link('daily','Finish today’s check-in')+' · '+link('inbox',f'{count} open in Inbox')+'</p></article>'
    items=agenda(db,now)
    foods,events=supplies.load()
    lots,_,_=supplies.replay(events)
    if not hold and mode not in ('Travel','Moving','Temporary accommodation'):
        for k,batches in lots.items():
            for a in batches:
                when=a.get('expiry') or a.get('best')
                if a['qty'] and when and when<=str(now+timedelta(days=7)):items.append((when,'stock',foods[k]['name']+' · Check label'))
    items.sort()
    out+='<article><h2>Needs attention</h2>'
    results,_=planning.project(db,planning.horizon())
    warnings=[]
    for k,b,low,d,n,rows in results:
        if low<(b['floor_cents'] or 0):warnings.append(link('outlook',f'{k} · below floor on {d}'))
    if get(db,"SELECT 1 FROM claims WHERE stage='Issued'"):warnings.append(link('claims','Check outstanding reimbursement · excluded from cash'))
    for key,b,low,d,n,rows in results:
        if b['kind']=='Chequing' and b['basis']=='Estimate':
            warnings.append(link('outlook',f"{key} · verify {cash(b['cents'])} estimate · {cash(n)} after listed movements through {planning.horizon():%b %d}"))
    if hold:warnings.append(link('preferences','Pantry on hold · resume after move-in'))
    for d,k,v in items:
        if d<=day:warnings.append(link(k,d+' · '+v))
    out+=('<ul>'+''.join('<li>'+a+'</li>' for a in warnings[:4])+'</ul>' if warnings else '<p>No urgent items in the dated records.</p>')
    if len(warnings)>4:out+='<details><summary>More today</summary>'+'<br>'.join(warnings[4:])+'</details>'
    def events_html(rows):
        return ''.join('<p>'+link(k,d+' · '+v)+'</p>' for d,k,v in rows)
    upcoming=[r for r in items if r[0]>day]
    if results:out+='<p class=muted>Check missing bills and card payments before spending. Pending income is excluded.</p>'
    out+='<h3>Tomorrow & upcoming</h3>'+(events_html(upcoming[:3]) or '<p>No upcoming dates recorded for 30 days.</p>')
    if len(upcoming)>3:out+='<details><summary>All dates through '+str(now+timedelta(days=30))+'</summary>'+events_html(upcoming[3:])+'</details>'
    out+='</article>'
    out+=record_review.panel(db,now,events,planning.observations(db),link)
    out+=spending.panel('today',day[:7],offline)
    out+='<details class=panel><summary>Last updates & coverage</summary>'
    rows=[(key,get(db,f'SELECT max(date) FROM {t} WHERE date<=?',(day,)) or 'Unknown') for key,t in [('Spending','transactions'),('Daily check-in','daily'),('Debt balances','debts'),('Training','training')]]
    rows.extend((k+' · '+r['basis'],r['date']) for k,r in planning.observations(db).items())
    rows.append(('Inventory',max([e['date'] for e in events],default='On hold' if hold else 'Unknown')))
    out+=table('Source|Latest date|Age',[(k,d,str((now-date.fromisoformat(d)).days)+' days' if d[:1].isdigit() else '—') for k,d in rows])
    return out+'<p>Local entries only. Check statements and diary totals for missing days.</p></details>'

def preferences(db,offline,form):
    mode,hold=settings(db)
    out='<article><h2>'+mode+'</h2><p>'+MODES[mode]+'</p>'
    if not offline:out+=form('preferences')+select('mode',MODES,mode)+f'<label>Through date (optional)<input type=date name=until_day value="{h(get(db,"SELECT until_day FROM settings"))}"></label><label><input type=checkbox name=pantry {"checked" if hold else ""}> Hold pantry counts until I resume</label><button>Apply mode</button></form>'
    return out+'</article>'+table('Mode|Today',MODES.items())+'<p>Modes only adjust Today and shopping prompts. Essential tasks remain visible. The full Cleaning schedule and calendar events stay in place. Pantry hold stays on until unchecked.</p>'

def history(db,offline,form):
    if offline:return '<p>Open the live app to review local changes, backups and undo.</p>'
    files=[f.name for f in safeguards.ROOT.iterdir()]
    out='<article><h3>Private local backups</h3>'+table('Frequency|Latest',[(k,max((f for f in files if f.startswith(prefix)),default='Next startup')) for k,prefix in [('Daily','day-'),('Weekly','week-'),('Monthly','finance-')]])+'<p>Created on first open or save each period. Use Encrypted-Backup.command with the app stopped for a password-protected copy on a separate drive. Restore instructions are in Start-Here.md.</p></article>'
    row=db.execute('SELECT * FROM journal WHERE undone=0 ORDER BY id DESC LIMIT 1').fetchone()
    if row:
        out+='<article><h3>Undo latest change</h3>'+form('backups')+f"""<input type=hidden name=action value=undo><input type=hidden name=number value="{row['id']}"><button class=remove onclick="return confirm('Undo the latest saved change?')">Undo {h(row['subject'])} · {h(row['stamp'])}</button></form></article>"""
    rows=[]
    for r in db.execute('SELECT * FROM journal ORDER BY id DESC LIMIT 100'):
        changes=json.loads(r['details'])
        rows.append((r['stamp'],r['source'],r['subject'],', '.join(sorted({v[0] for v in changes['rows']}|set(changes['files']))),'Reversed' if r['undone'] and r['subject']!='backups undo' else 'Logged'))
    return out+table('Time|Source|Change|Affected records|State',rows)

def task_tools(db,q,form):
    now=date.today()
    items=[]
    for r in db.execute("SELECT * FROM tasks WHERE first_due!=''"):
        due=dashboard.window(r,now)
        if dashboard.checked(db,r,due):due+=timedelta(days=int(r['every_days']))
        if r['snooze']:due=max(due,date.fromisoformat(r['snooze']))
        minutes=int(r['minutes'] or (5 if r['area'] in ('Kitchen reset','Training laundry') else 15))
        items.append((due,minutes,r['id'],r))
    out='<article><h3>Time available</h3><p>Estimates default to 5 minutes for kitchen and training resets and 15 otherwise. Edit durations and supplies below. Suggestions include the next week.</p>'
    for budget in (5,15,30):
        left=budget;lines=[]
        for d,n,i,r in sorted(items):
            if n<=left and d<=now+timedelta(days=7) and (not r['snooze'] or r['snooze']<=str(now)):
                lines.append(f'{r["task"]} · {n} min');left-=n
        out+=f'<details><summary>{budget} minutes</summary>'+h(' / '.join(lines) or 'Nothing fits right now.')+'</details>'
    out+='</article>'
    if not q.get('offline') and items:
        out+='<details class=panel><summary>Complete early or snooze a task</summary>'+form('tasks')+'<label>Next occurrence<select name=chore>'+''.join(f'<option value="{i}">{d} · {h(r["task"])} · {h(r["supplies"] or "")}</option>' for d,n,i,r in sorted(items))+'</select></label><label>Snooze until<input name=until_day type=date></label><button name=action value=snooze>Snooze</button><button name=action value=early>Completed today</button></form></details>'
    return out

def task_action(db,p):
    now=date.today()
    r=db.execute('SELECT * FROM tasks WHERE id=?',(p['chore'],)).fetchone()
    check(r and r['first_due'],'Task no longer scheduled.')
    if p['action']=='snooze':
        check(date.fromisoformat(p['until_day'])>now,'Select a future date.')
        db.execute('UPDATE tasks SET snooze=? WHERE id=?',(p['until_day'],r['id']))
    else:
        due=dashboard.window(r,now)
        if dashboard.checked(db,r,due):due+=timedelta(days=int(r['every_days']))
        check(due<=now+timedelta(days=7) and r['last_done']!=str(now),'Select an unfinished chore within one week.')
        db.execute('INSERT INTO cleaning_log VALUES(?,?,?)',(r['id'],str(due),str(now)))
        db.execute("UPDATE tasks SET last_done=?,snooze='' WHERE id=?",(str(now),r['id']))

def suggestions(db,text):
    check(text.strip() and len(text)<4000,'Enter a short note.')
    rows=[]
    for item in re.split(r'[,;\n]+|\s+and\s+(?=need|booked|paid|bought|finished|replace|spent|opened|ran|schedule)',text,flags=re.I):
        item=item.strip()
        if not item:continue
        match=re.search(r'\$\s*(\d+(?:\.\d{1,2})?)\b',item)
        kind='Expense' if match else 'Stock' if re.search(r'finished|opened|ran out',item,re.I) else 'Appointment' if re.search(r'booked|dentist|appointment',item,re.I) else 'Replacement' if re.search('replace',item,re.I) else 'Task'
        category='Household' if re.search('tooth|cleaner|soap|toilet',item,re.I) else 'Groceries' if re.search('milk|grocery|groceries|oats',item,re.I) else ''
        for name,cat in db.execute("SELECT description,category FROM transactions WHERE length(description)>2 GROUP BY description,category ORDER BY count(*) DESC"):
            if name.lower() in item.lower():category=cat;break
        d=re.search(r'\b\d{4}-\d{2}-\d{2}\b',item)
        day=d[0] if d else str(date.today()+timedelta(days=1)) if 'tomorrow' in item.lower() else ''
        rows.append((item,kind,match[1] if match else '',category,day))
    check(rows and len(rows)<=30,'Capture between one and thirty items.')
    return rows

def inbox_capture(db,q,form):
    if q.get('offline'):return ''
    out='<article><h3>Capture a mixed note</h3><p>Separate items with commas or lines. Review the suggested category, date and amount before saving. Nothing posts to Spending until confirmed.</p>'+form('inbox')+'<textarea name=capture placeholder="Bought toothpaste for $6.99, finished milk, booked dentist for February and need to replace running shoes" required rows=3></textarea><button name=action value=preview>Preview</button></form></article>'
    if q.get('capture'):
        out+=form('inbox')
        for i,(note,kind,cost,cat,day) in enumerate(suggestions(db,q['capture'])):
            out+=f'<article class="cards wide"><label>Proposed item<input name=item_{i} value="{h(note)}"></label>'+select('kind_'+str(i),OPTIONS['inbox','kind'],kind,'Type')+f'<label>CAD<input type=number name=cost_{i} value="{h(cost)}" min=0 step=.01></label><label>Category<input name=cat_{i} value="{h(cat)}"></label><label>Date<input type=date name=due_{i} value="{h(day)}"></label></article>'
        out+='<button name=action value=capture>Save to Inbox</button></form>'
    return out

def special(app,db,p):
    import supplies
    k=p['page'];a=p.get('action')
    if k in ('products','receipts','stock','batches') or (k=='templates' and a=='log'):supplies.update(app,db,p)
    elif k=='preferences':
        check(p['mode'] in MODES,'Invalid mode.')
        if p.get('until_day'):check(date.fromisoformat(p['until_day'])>=date.today(),'Choose today or later.')
        db.execute('UPDATE settings SET mode=?,until_day=?,pantry=?',(p['mode'],p.get('until_day',''),int(bool(p.get('pantry')))))
    elif k=='backups' and a=='undo':
        safeguards.undo(db,p['number'])
        app.run()
    elif k=='flows' and a=='settle':
        import planning
        planning.settle(app,db,p)
    elif k=='tasks' and a in ('snooze','early'):task_action(db,p)
    elif k=='inbox' and a=='capture':
        for i in range(30):
            if p.get('item_'+str(i)):
                app._update(db,{'page':'inbox','item':p['item_'+str(i)],'kind':p['kind_'+str(i)],'amount_cents':p.get('cost_'+str(i),''),'category':p.get('cat_'+str(i),''),'due':p.get('due_'+str(i),''),'status':'Open'})
    elif k=='inbox' and a=='post':
        r=db.execute("SELECT * FROM inbox WHERE id=? AND kind='Expense' AND status='Open'",(p['entry'],)).fetchone()
        check(r and p['date']<=str(date.today()) and app.money(p['cents'])>0,'Check open expense, amount and date.')
        import reviewbox
        if 'version' in p:check(reviewbox.version(r)==p['version'],'Entry changed. Reload before posting.')
        check(not get(db,'SELECT 1 FROM evidence WHERE inbox_id=?',(r['id'],)),'Do not post from email. Link a verified transaction.')
        check(not get(db,'SELECT id FROM transactions WHERE date=? AND cents=? AND (category=? OR description=?)',(p['date'],app.money(p['cents']),p['category'],r['item'])),'Possible duplicate. Check Spending before posting.')
        app._update(db,dict(page='transactions',description=r['item'],category=p['category'],cents=p['cents'],date=p['date'],account=p.get('account','')))
        db.execute("UPDATE inbox SET status='Done' WHERE id=?",(r['id'],))
    else:return False
    return True
