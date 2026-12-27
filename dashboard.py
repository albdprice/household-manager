"""Household dashboard. Calculations use local records, never post planned activity."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from html import escape
import finance, preferences as pref

SCHEMAS={
    'debts':dict(account='text',date='date',cents='number',notes='text'),
    'applications':dict(employer='text',role='text',stage='text',deadline='date',interview='date',follow_up='date',next_action='text',notes='text'),
}
STAGES=('Interested','Preparing','Applied','Interview','Offer','Accepted','Declined','Rejected','Withdrawn','Closed')
CLOSED=STAGES[5:]

def init(db):
    if 'first_due' not in {r[1] for r in db.execute('PRAGMA table_info(tasks)')}:
        db.execute('ALTER TABLE tasks ADD COLUMN first_due TEXT')
    db.execute('''CREATE TABLE IF NOT EXISTS cleaning_log(
        task_id INTEGER NOT NULL, due TEXT NOT NULL, completed TEXT NOT NULL,
        PRIMARY KEY(task_id,due))''')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS debt_day ON debts(account COLLATE NOCASE,date)')

def cash(n):
    return f'${n/100:,.2f}'

def link(k,label,offline):
    return '<a href="'+(('#' if offline else '/?page=')+k)+'">'+escape(label)+'</a>'

def window(row,today):
    if 'schedule' in row.keys() and row['schedule']=='From completion' and row['last_done'] and row['every_days']:
        return date.fromisoformat(row['last_done'])+timedelta(days=int(row['every_days']))
    start=row['first_due']
    interval=int(row['every_days'] or 0)
    if not start or not interval:
        if row['last_done'] and interval:
            return date.fromisoformat(row['last_done'])+timedelta(days=interval)
        return today
    first=date.fromisoformat(start)
    if first>today:return first
    return first+timedelta(days=((today-first).days//interval)*interval)

def checked(db,row,due):
    return bool((row['last_done'] and row['last_done']>=due.isoformat()) or
                db.execute('SELECT 1 FROM cleaning_log WHERE task_id=? AND due=?',(row['id'],due.isoformat())).fetchone())

def save_checks(db,p,today):
    if p.get('asof')!=today.isoformat():raise ValueError('Day changed. Refresh the checklist.')
    for key in p:
        if not key.startswith('seen_'):continue
        task_id=int(key[5:])
        row=db.execute('SELECT * FROM tasks WHERE id=?',(task_id,)).fetchone()
        if not row or not row['first_due']:raise ValueError('Refresh the checklist.')
        due=window(row,today)
        if due>today or p[key]!=due.isoformat():raise ValueError('Schedule changed. Refresh the checklist.')
        was=p.get('was_'+str(task_id))=='1'
        now=p.get('tick_'+str(task_id))=='1'
        if now==was:continue
        if checked(db,row,due)!=was:raise ValueError('Checklist changed. Refresh first.')
        if now:
            db.execute('INSERT INTO cleaning_log VALUES (?,?,?)',(task_id,due.isoformat(),today.isoformat()))
            last=today.isoformat()
        else:
            original=db.execute('SELECT completed FROM cleaning_log WHERE task_id=? AND due=?',(task_id,due.isoformat())).fetchone()
            if not original or original[0]!=today.isoformat():raise ValueError('Only today’s checks can be undone here.')
            db.execute('DELETE FROM cleaning_log WHERE task_id=? AND due=?',(task_id,due.isoformat()))
            last=db.execute('SELECT max(completed) FROM cleaning_log WHERE task_id=?',(task_id,)).fetchone()[0] or ''
        db.execute('UPDATE tasks SET last_done=? WHERE id=?',(last,task_id))

def cleaning(db,today,offline,form,section='chores'):
    import organizer
    mode=organizer.settings(db)[0]
    active=[];later=[];done=0;skipped=0
    for r in db.execute("SELECT * FROM tasks WHERE first_due IS NOT NULL AND first_due!='' ORDER BY area,id"):
        if section=='chores' and organizer.paused(mode,r['area'],r['priority']):
            skipped+=1
            continue
        due=window(r,today)
        if r['snooze'] and r['snooze']>str(today):
            later.append((date.fromisoformat(r['snooze']),escape(r['task'])))
            continue
        name=escape(r['task'])
        if r['minutes']:name+=f' · {int(r["minutes"])} min'
        if r['supplies']:name+=' · '+escape(r['supplies'])
        complete=checked(db,r,due)
        if due>today or (complete and r['last_done']!=today.isoformat()):
            next_day=due if due>today else due+timedelta(days=int(r['every_days']))
            if checked(db,r,next_day):next_day+=timedelta(days=int(r['every_days']))
            later.append((next_day,name))
            continue
        done+=int(complete)
        i=r['id']
        tag='Done' if complete else 'Today' if due==today else 'Due '+str(due)
        line=f'<label class="chore"><input type=checkbox name=tick_{i} value=1 {"checked" if complete else ""} {"disabled" if offline else ""}><span>{name}</span><em>{tag}</em></label>'
        if not offline:
            line+=f'<input type=hidden name=seen_{i} value="{due}"><input type=hidden name=was_{i} value="{int(complete)}">'
        active.append(line)
    out=f'<article id="{section}"><h2>Cleaning</h2>'
    if skipped:out+=f'<p>{skipped} routines paused on Today. All tasks remain in Cleaning.</p>'
    if active:
        out+=f'<p>{done} of {len(active)} checked · Current cycle</p>'
        if not offline:out+=form('home')+f'<input type=hidden name=action value=clean><input type=hidden name=asof value="{today}">'
        out+=''.join(active)
        if not offline:out+='<button>Save checklist</button></form>'
    else:out+='<p>No scheduled chores outstanding today.</p>'
    if later:
        if not active:
            soon=min(later)[0]
            out+=f'<b>Next checklist · {soon}</b>'+''.join(f'<label class="chore"><input type=checkbox disabled><span>{n}</span></label>' for d,n in sorted(later) if d==soon)
            later=[entry for entry in later if entry[0]!=soon]
        if later:
            out+='<details><summary>Later · '+str(min(later)[0])+'</summary><ul>'+''.join(f'<li>{d} · {n}</li>' for d,n in sorted(later))+'</ul></details>'
    return out+link('tasks','Schedule and history',offline)+'</article>'

def history(db):
    rows=db.execute('SELECT completed,due,task FROM cleaning_log JOIN tasks ON tasks.id=task_id ORDER BY completed DESC,task LIMIT 50')
    return '<article><details><summary>Recent completions</summary><ul>'+''.join(f'<li>{r[0]} · {escape(r[2])} (scheduled {r[1]})</li>' for r in rows)+'</ul></details></article>'

def coverage(foods,events,cart):
    stock=Counter()
    received=False
    for event in events:
        if event['type']=='receipt':
            stock.update(event['amounts'])
            if event['id']==cart['id']:received=True
        else:stock[event['id']]+=event['delta']
    incoming={} if received else {i['id']:i['packs']*foods[i['id']]['pack'] for i in cart['lines']}
    rows=[]
    for key,f in foods.items():
        if f.get('group')=='Household':continue
        weekly=f['weekly_use']
        if not weekly:continue
        amount=stock.get(key)
        days=None if amount is None else amount*7/weekly
        rows.append((days,f['name'],amount,f['unit'],weekly,incoming.get(key,0),f['location']))
    return sorted(rows,key=lambda r:(r[0] is None,r[0] or 0,r[1]))

def stock_view(rows,today):
    low=sum(d is not None and d<7 for d,*_ in rows)
    unknown=sum(d is None for d,*_ in rows)
    out=f'<article><h3>Grocery depletion</h3><p>{low} below seven days · {unknown} need a count. Uses recorded stock and the weekly menu. Log use before checking. Pending quantities are separate. Dates estimate depletion, not expiry.</p>'
    out+='<table><tr><th>Food</th><th>On hand</th><th>Per week</th><th>Estimated cover</th><th>Pending</th></tr>'
    for days,name,qty,unit,weekly,pending,loc in rows:
        u=escape(unit)
        when='Count first' if days is None else 'Out' if not days else f'{days:.1f} days · '+(today+timedelta(days=int(days))).isoformat() if days<3650 else 'Over 10 years'
        amount='—' if qty is None else f'{qty:g} {u}'
        out+=f'<tr><td>{escape(name)} · {escape(loc)}</td><td>{amount}</td><td>{weekly:g} {u}</td><td>{when}</td><td>{pending:g} {u}</td></tr>'
    return out+'</table></article>'

def jobs(db,today,offline):
    items=[];active=0
    for r in db.execute('SELECT * FROM applications'):
        if r['stage'] in CLOSED:continue
        active+=1
        for field in ('deadline','interview','follow_up'):
            if not r[field] or (field=='deadline' and r['stage'] in ('Applied','Interview','Offer')):continue
            d=r[field]
            label='Review past date' if d<str(today) else 'Today' if d==str(today) else 'Upcoming'
            items.append((d,f"{label} · {d} · {field.replace('_',' ')} · {r['employer']} / {r['role']} · {r['next_action'] or ''}"))
    return '<article><h3>'+link('applications','Applications',offline)+f' · {active} active</h3><ul>'+''.join('<li>'+escape(t)+'</li>' for _,t in sorted(items)[:8])+'</ul><p>Use [Job] in iCloud titles and ask for a calendar refresh. A deadline alone does not imply submission.</p></article>'

def score(db,today,rows,offline):
    import weighins
    start=today-timedelta(days=6)
    dates=(str(start),str(today))
    steps,water=db.execute("SELECT count(steps),count(water_ml) FROM daily WHERE date BETWEEN ? AND ?",dates).fetchone()
    _,measured=weighins.week(weighins.history(db,today,7)[1])
    workouts=db.execute("SELECT count(*) FROM training WHERE coalesce(entry_type,'Completed')='Completed' AND date BETWEEN ? AND ? AND (minutes>0 OR distance_km>0)",dates).fetchone()[0]
    import organizer
    mode,hold=organizer.settings(db)
    due=done=0
    for r in db.execute("SELECT * FROM tasks WHERE first_due!='' AND every_days>0"):
        if organizer.paused(mode,r['area'],r['priority']):continue
        first=date.fromisoformat(r['first_due'])
        for i in range(7):
            d=start+timedelta(days=i)
            if d>=first and (d-first).days%int(r['every_days'])==0:
                due+=1
                done+=bool(db.execute('SELECT 1 FROM cleaning_log WHERE task_id=? AND due=?',(r['id'],str(d))).fetchone())
    bills=db.execute('SELECT count(*) FROM bills WHERE due<=?',(str(today+timedelta(days=7)),)).fetchone()[0]
    gear=db.execute("SELECT count(*) FROM gear WHERE next_service!='' AND next_service<=?",(str(today+timedelta(days=7)),)).fetchone()[0]
    low=sum(d is not None and d<7 for d,*_ in rows)
    missing=sum(d is None for d,*_ in rows)
    spend=db.execute('SELECT sum(cents) FROM transactions WHERE date BETWEEN ? AND ?',dates).fetchone()[0]
    items=[('Daily totals',f'{steps}/7 steps · {water}/7 water · {measured}/7 weight','daily'),('Cleaning',f'{done}/{due} scheduled' if due else 'No tasks scheduled','tasks'),('Training',f'{workouts} logged','training'),('Net logged',cash(spend) if spend is not None else 'No records','transactions'),('Groceries','Paused' if hold or mode in ('Temporary accommodation','Moving','Travel') else f'{low} low · {missing} uncounted','depletion'),('Due through next week',f'{bills} bills · {gear} gear checks','bills')]
    return f'<article><h3>Weekly scorecard · {start:%b %d} – {today:%b %d}</h3><div class="score">'+''.join('<div>'+link(k,label,offline)+'<b>'+value+'</b></div>' for label,value,k in items)+'</div><p class=muted>Last seven days of records. Gaps indicate missing logs. Bills and gear include overdue reminders.</p></article>'

def debt_graph(db):
    groups=defaultdict(list)
    for r in db.execute('SELECT account,date,cents FROM debts ORDER BY date,id'):
        groups[r[0].casefold()].append(tuple(r))
    if not groups:return '<article>Enter dated account balances to start the debt chart.</article>'
    total=sum(rr[-1][2] for rr in groups.values())
    out=f'<article><h2>Debt balances · {cash(total)}</h2><p>Latest recorded balance per account, potentially from different dates. Pending charges and repayments do not update these automatically. Each chart uses its own scale.</p>'
    for rows in sorted(groups.values(),key=lambda rr:-rr[-1][2]):
        name,day,n=rows[-1]
        peak=max(1,max(v for _,_,v in rows))
        diff=rows[0][2]-n
        delta='Baseline only' if len(rows)==1 else cash(abs(diff))+(' paid down' if diff>0 else ' increase' if diff<0 else ' change')
        out+=f'<h3>{escape(name)} · {delta}</h3>'
        for _,d,v in (rows[:1]+rows[-11:] if len(rows)>12 else rows):
            out+=f'<div class="spendbar"><span>{d}</span><div class="rail"><div class="used" style="width:{100*v/peak:.2f}%"></div></div><b>{cash(v)}</b></div>'
    return out+'</article>'

def allowance(db,today):
    payday=next((d for d in pref.ACTIVE_PAY if d>today),None)
    bal=next((r for r in finance.td_balances(db) if r[0]<=str(today)),None)
    end=payday or today+timedelta(days=30)
    reserves=[(r[0]+' · '+r[1],r[2]) for r in db.execute('SELECT name,due,cents FROM bills WHERE due<? ORDER BY due',(str(end),))]
    if pref.RULES:pref.RULES.additional_reserves(db,today,bal,reserves)
    def amount(label,n):
        value='' if n is None else f'{n/100:.2f}'
        return f'<label>{escape(label)}<input type=number min=0 step=0.01 inputmode=decimal required value="{value}"></label>'
    out=f"""<article class=allow><h2>Until payday</h2><p>Primary balance as of {bal[0] if bal else 'unknown'}. Confirm the current balance and next deposit. Reserve only unpaid amounts. Set anything already covered to zero. Exclude pending reimbursements.</p>
    <form onsubmit="return false" oninput="calculateAllowance(this)" data-day="{today}">
    <label>Next pay<input required type=date min="{today+timedelta(days=1)}" value="{payday or ''}"></label>"""
    out+=amount('Available primary balance',bal[1] if bal else None)
    for label,n in reserves:out+=amount(label,n)
    out+=amount('Other unpaid costs through payday',None)+amount('Cash buffer',None)
    subtotal='' if not bal else f'<p class="muted">After prefilled reserves only · {cash(bal[1]-sum(r[1] for r in reserves))}. Confirm all inputs before using this estimate.</p>'
    return out+subtotal+"""<output aria-live=polite>Enter remaining costs and buffer, including zero if confirmed.</output></form>
    <p class=muted>Include groceries, utilities, transfers, debt, upcoming card payments and any other essentials once. The prefilled bill list uses the original pay window. Review it if you change the date. This calculator does not save or move money.</p>
    <script>
    function calculateAllowance(f){
      const out=f.querySelector('output');
      if(!f.checkValidity()){out.textContent='Complete each field to calculate.';return}
      const days=(f.querySelector('input[type=date]').valueAsNumber-Date.parse(f.dataset.day))/86400000;
      const [balance,...costs]=Array.from(f.querySelectorAll('input[type=number]'),x=>Math.round(x.valueAsNumber*100));
      const left=balance-costs.reduce((a,b)=>a+b,0);
      const money=n=>(n/100).toLocaleString('en-CA',{style:'currency',currency:'CAD'});
      out.textContent=left<0?money(-left)+' short · $0 discretionary':money(left)+' over '+days+' days · '+money(Math.floor(left/days))+'/day · '+money(Math.floor(left*Math.min(7,days)/days))+' for the next '+Math.min(days,7)+' days';
    }
    </script></article>"""
