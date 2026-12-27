"""Local review checklists and financial context. No network access or writes."""
from datetime import date, timedelta
from html import escape
from pathlib import Path
import json, re, calendar
import finance, preferences as pref

def money(n):
    return '—' if n is None else f'${n/100:,.2f}'

def checklists(today, schedule):
    def upcoming(i,entry):
        start=date.fromisoformat(entry['date'])
        if i==5:
            return next((date.fromisoformat(x) for x in entry['dates'] if x>=today.isoformat()),None)
        d=max(today,start)
        while not (i==0 or (i==1 and d.weekday()==3) or
                   (i==2 and d.day==2) or (i==3 and d.day==20 and d.month in (1,4,7,10)) or
                   (i==4 and (d.month,d.day)==(1,23))):
            d+=timedelta(days=1)
        return d
    parts=[]
    for i,e in enumerate(schedule):
        d=upcoming(i,e)
        label=('Today' if d==today else d.strftime('%a %b %d, %Y')) if d else 'Confirm next pay schedule'
        steps=''.join('<li>'+escape(step.partition('. ')[2])+'</li>' for step in e['steps'])
        parts.append((d or date.max,e['start'],f"""<details><summary><b>{label} · {e['start']}–{e['end']}</b> · {escape(e['name'])}</summary><ol>{steps}</ol></details>"""))
    return '<article class="review"><h3>What to send and when</h3>Local time · Open a review for the steps. Calendar reminders do not submit data.'+''.join(r[2] for r in sorted(parts))+'</article>'

def next_window(timing,today):
    """Approximate next reference window. No posting, no assumed payment."""
    if timing in ('Weekly · Mon','Weekly · Wed'):
        target=0 if timing.endswith('Mon') else 2
        return today+timedelta(days=(target-today.weekday())%7)
    if timing=='Monthly · payday':
        return next((d for d in pref.ACTIVE_PAY if today<=d),None)
    match=re.search(r'~(\d+)(?:st|nd|rd|th)',timing or '')
    for offset in (0,1):
        m=today.month-1+offset
        y,m=today.year+m//12,m%12+1
        last=calendar.monthrange(y,m)[1]
        if match:day=min(last,int(match[1]))
        elif timing in ('Month end','Monthly · end'):day=last
        elif timing in pref.CONFIG.get('special_timing',{}):
            year,first,final,day=pref.CONFIG['special_timing'][timing]
            if year!=y or not first<=m<=final:continue
        else:continue
        if 1<=day<=last and date(y,m,day)>=today:return date(y,m,day)
    return None

def dashboard(db,offline=False,today=None):
    today=today or date.today()
    month=today.isoformat()[:7]
    previous=(today.replace(day=1)-timedelta(days=1)).isoformat()[:7]
    schedule=json.loads(Path('review_schedule.json').read_text())
    def link(page,label):
        return '<a href="'+(('#' if offline else '/?page=')+page)+'">'+label+'</a>'
    def note(topic,title):
        return db.execute("SELECT details FROM notes WHERE topic=? AND title=? ORDER BY id DESC LIMIT 1",(topic,title)).fetchone()
    close=note('Month close',previous)
    data=finance.monthly_data(db)
    budget=data['months'].get(month,{})
    net,count=db.execute("SELECT sum(cents),count(*) FROM transactions WHERE substr(date,1,7)=?",(month,)).fetchone()
    balance=next(iter(finance.td_balances(db)),None)
    limit,n=db.execute("SELECT sum(cents),count(*) FROM budgets WHERE month=?",(month,)).fetchone()
    cards=[('Primary balance · '+balance[0] if balance else 'Primary balance',money(balance[1]) if balance else 'Unknown'),
           (month+' · Net logged',money(net) if count else 'No entries'),
           ('Category limits',money(limit) if n else 'Unset')]
    out='<h2>Household finances</h2><div class=cards>'+''.join(f'<article>{escape(k)}<strong>{v}</strong></article>' for k,v in cards)+'</div>'
    out+=f'<p>{count} entries · Partial records. Compare '+link('transactions','Spending')+' with statements before using '+link('monthly','Monthly finances')+'. '+link('balances','Update balance')+' · '+link('budgets','Cash plan')+'</p>'
    out+='<article class=hero><h3>What needs confirmation</h3>'
    if pref.RULES:out+=pref.RULES.reminders(db,today,balance,data,note,money)
    if close:
        out+='<p>'+previous+' close · '+escape(close[0])+'</p>'
    else:
        out+=f'<p>{previous} · No close recorded. Send full activity, opening and closing balances, and pending items. Record the outcome in Notes with topic “Month close” and title “{previous}”.</p>'
    out+='</article>'
    bills=db.execute('SELECT due,name,cents FROM bills WHERE due<=? ORDER BY due,name',((today+timedelta(days=30)).isoformat(),))
    due=''.join(f'<li>{"Overdue · " if d<today.isoformat() else ""}{escape(d)} · {escape(name)} · {money(amount)}</li>' for d,name,amount in bills)
    out+='<article><h3>Dated bills · overdue and next 30 days</h3><ul>'+(due or '<li>No dated bills recorded in this window.</li>')+'</ul>Confirm payment before advancing the date in '+link('bills','Bills')+'.'
    out+='<h3 style="margin-top:18px">Recurring charges and transfers</h3><p>Reference amounts per occurrence. Timing can be approximate. Some amounts are already in the budget or on a card. Do not add these to the bills total.</p>'
    rows=db.execute("""SELECT name,cents,timing,status,source FROM recurring
        WHERE lower(status) NOT IN ('cancelled','covered','pending','deposited','reconciled','income estimate')
        ORDER BY CASE WHEN status='Transfer' THEN 1 ELSE 2 END,name""")
    entries=[]
    windows=[]
    for name,cents,timing,status,source in rows:
        until=pref.CONFIG.get('skip_after',{}).get(name)
        if until and str(today)>until:continue
        estimate=next_window(timing,today)
        if estimate and estimate<=today+timedelta(days=30):
            windows.append((estimate,name,cents))
        cells=(name,money(cents),timing,status,source)
        entries.append('<tr>'+''.join('<td>'+escape(str(v or ''))+'</td>' for v in cells)+'</tr>')
    if windows:
        out+='<h4>Next estimated windows · one occurrence per item</h4><ul>'
        for when,name,amount in sorted(windows):
            out+=f'<li>~{when:%b %d} · {escape(name)} · {money(amount)}</li>'
        out+='</ul>'
    out+='<details><summary>Review ' +str(len(entries))+' items and renewal windows</summary><table><tr><th>Item</th><th>CAD</th><th>Timing</th><th>Status</th><th>Evidence</th></tr>'+''.join(entries)+'</table></details></article>'
    if budget:
        import planning
        bars=[]
        for k,r in sorted(budget.items(),key=lambda pair: -(pair[1].get('spent') or 0)):
            spent=r.get('spent')
            cap=r.get('limit')
            label='No limit' if cap is None else money(cap-(spent or 0))+' left'
            bars.append(f'<tr style="border-left:5px solid {planning.colour(k)}"><td>{escape(k)}</td><td>{money(spent)}</td><td>{money(cap)}</td><td>{label}</td></tr>')
        out+='<article><details><summary>'+month+' · Spending by category</summary><table><tr><th>Category</th><th>Net logged</th><th>Limit</th><th>Remaining</th></tr>'+''.join(bars)+'</table></details></article>'
    out+=checklists(today,schedule)
    jobs=db.execute("SELECT title,details FROM notes WHERE topic='Job' ORDER BY title")
    items=''.join('<li>'+escape(r[0])+' · '+escape(r[1] or '')+'</li>' for r in jobs)
    if not items:return out
    return out+'<article><h3>Job calendar notes</h3><p>Use “[Job] Employer — Role — Deadline or interview” in iCloud. Ask for a calendar review to refresh this list. It does not sync automatically.</p><ul>'+(items or '<li>No job dates saved yet.</li>')+'</ul></article>'
