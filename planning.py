"""Financial views calculated in integer cents. No automatic payments."""
from datetime import date,timedelta
from collections import defaultdict
import json, math, calendar
import finance, reviews, preferences as pref
from organizer import get, h, table, cash

PALETTE={
    'Housing':'#4876ad','Food':'#388263','Subscriptions':'#8358a7','Transport':'#c3692d',
    'Household':'#bc9221','Telecom':'#92644d','Training':'#459abb','Personal':'#bc6383',
    'Banking':'#424d5b','Other':'#89939a'}
def family(name):
    s=name.lower()
    for group,words in zip(PALETTE,('rent housing utilities','grocer food','subscription software digital','transport transit fuel','household supplies','telecom internet wireless','training coaching swim','discretionary dining leisure','bank card interest debt')):
        if any(w in s for w in words.split()):return group
    return 'Other'
def colour(name):return PALETTE[family(name)]
def enrich(db,months):
    for r in db.execute("SELECT * FROM flows WHERE kind='Payment' AND category!='' AND status!='Cancelled'"):
        entry=months.setdefault(r['date'][:7],{}).setdefault(r['category'],{})
        kind='reserved' if r['status'] in ('Pending','Planned') else 'settled'
        entry[kind]=entry.get(kind,0)+r['cents']
        if kind=='settled' and not r['transaction_id']:entry['unlinked']=entry.get('unlinked',0)+r['cents']
    for month,items in months.items():
        for name,r in items.items():
            r['colour']=colour(name)
            r['type']='Flexible' if family(name) in ('Food','Household','Personal','Transport') else 'Irregular' if name in pref.CONFIG.get('irregular',[]) or family(name)=='Other' else 'Fixed'

def observations(db,asof=None):
    asof=str(asof or date.today())
    seen={}
    for day,amount in db.execute("SELECT date,cents FROM balances WHERE date<=? ORDER BY date",(asof,)):
        seen[pref.PRIMARY]=dict(account=pref.PRIMARY,date=day,cents=amount,kind='Chequing',floor_cents=None,
                               basis='Estimate' if day in pref.CONFIG.get('estimates',[]) else 'Confirmed')
    for r in db.execute('SELECT * FROM accounts WHERE date<=? ORDER BY date,id',(asof,)):
        if r['account'] not in seen or seen[r['account']]['date']<=r['date']:seen[r['account']]=dict(r)
    return seen

def movements(db,end):
    for r in db.execute("SELECT * FROM flows WHERE date<=? AND status!='Cancelled'",(str(end),)):
        yield r['date'],r['name'],r['account'],r['cents']*(1 if r['kind']=='Income' else -1),r['status']
        if r['kind']=='Transfer':yield r['date'],r['name'],r['destination'],r['cents'],r['status']
    for r in db.execute("SELECT * FROM claims WHERE stage IN ('Deposited','Reconciled')"):
        yield r['deposited'],r['name'],r['account'],r['cents'],r['stage']
    for r in db.execute("""SELECT * FROM transactions WHERE date<=? AND account!='' AND NOT EXISTS
        (SELECT 1 FROM flows WHERE transaction_id=transactions.id AND status!='Cancelled')""",(str(min(end,date.today())),)):
        yield r['date'],r['description'] or r['category'],r['account'],-r['cents'],'Spending'

def project(db,end,trace=None):
    today=str(date.today())
    bases=observations(db)
    entries=defaultdict(list)
    missing=set()
    for d,name,key,cents,status in sorted(movements(db,end),key=lambda r:(r[0],r[3])):
        if d>str(end):continue
        if key not in bases:
            if status!='Spending':missing.add(key)
            continue
        if status not in ('Planned','Pending') and d<=bases[key]['date']:continue
        entries[key].append((d,name,cents,status))
    results=[]
    for key,base in bases.items():
        running=low=base['cents']
        day=today
        points=[(today,running)]
        data=[]
        for d,name,cents,status in entries[key]:
            if cents>0 and status in ('Pending','Planned'):
                data.append((d,name,status+' · excluded',cash(cents),cash(running)))
                continue
            running+=cents
            if d<today:
                low=running
                points[0]=(today,running)
            else:
                points.append((d,running))
                if running<low:low,day=running,d
            data.append((d,name,status,cash(cents),cash(running)))
        if trace is not None:trace[key]=points
        results.append((key,base,low,day,running,data))
    return results,missing


def cash_chart(key, points, end, floor, rows):
    """Use unrounded running balances, including separate movements on the same day."""
    today = date.fromisoformat(points[0][0])
    span = max((end-today).days, 1)
    minimum_day, minimum = min(points, key=lambda r:r[1])
    bottom = min(minimum, floor)
    top = max(max(n for d,n in points), floor)
    if top == bottom:
        top += 100
        bottom -= 100
    def x(day):
        return round(117+471*(date.fromisoformat(day)-today).days/span,1)
    def y(cents):
        return round(147-122*(cents-bottom)/(top-bottom),1)
    path = f'M117 {y(points[0][1])}'
    for day,n in points[1:]:
        path += f'H{x(day)}V{y(n)}'
    path += 'H588'
    low_color = '#ac3e23' if minimum<floor else '#156758'
    reserved = sum(status in ('Pending','Planned') for _,_,status,_,_ in rows)
    excluded = sum(status.endswith(' · excluded') for _,_,status,_,_ in rows)
    out = ['<figure class="cash-track"><div class="axis">',
           '<svg viewBox="0 0 610 188" role="img">',
           f'<title>{h(key)} · low {cash(minimum)} on {minimum_day} · floor {cash(floor)}</title>']
    for n in [top, (top+bottom)//2, bottom]:
        out.append(f'<path d="M117 {y(n)}H588" stroke="#d4e2de"/><text x="109" y="{y(n)+4}" text-anchor="end">{cash(n)}</text>')
    out += [f'<path d="{path}V147H117Z" fill="#d7efe2" opacity=".65"/>',
            f'<path d="M117 {y(floor)}H588" stroke="#b46517" stroke-width="2" stroke-dasharray="5 4"/>',
            f'<path d="{path}" fill="none" stroke="#126958" stroke-width="3"/>',
            f'<circle cx="{x(minimum_day)}" cy="{y(minimum)}" r="5" fill="{low_color}" stroke="white"/>']
    offsets = [0,span//2,span] if span>=4 else [0,span] if today!=end else [0]
    for offset in offsets:
        d = today+timedelta(days=offset)
        align = 'start' if not offset else 'end' if offset==span else 'middle'
        out.append(f'<text x="{x(str(d))}" y="174" text-anchor="{align}">{d:%b %d}</text>')
    out.append(f'</svg></div><figcaption><strong>Low {cash(minimum)} · {minimum_day}</strong> · Dashed floor {cash(floor)} · Debits reserved {reserved} · Credits excluded {excluded}</figcaption></figure>')
    return ''.join(out)

def horizon():
    return next((d for d in pref.ACTIVE_PAY if d>date.today()),date.today()+timedelta(days=30))

def calendar_view(db,q):
    today=date.today()
    end=date.fromisoformat(q['until']) if q.get('until') else (today+timedelta(days=90) if q.get('offline') else horizon())
    out=f'<article><h2>Cash through {end}</h2><p>Account aliases must match exactly. Uses dated balances, subsequent Spending and cash movements. Planned debits stay reserved until cleared or cancelled. Expected credits are excluded. Review missing bills, renewals and debt payments separately below.</p>'
    if not q.get('offline'):out+=f'<form><input type=hidden name=page value=outlook><label>Through<input type=date name=until min="{today}" value="{end}"></label><button>Refresh</button></form><p><a href="/?page=accounts">Update balances</a> · <a href="/?page=flows">Schedule or reconcile</a> · <a href="/?page=claims">Check reimbursements</a></p>'
    if end<today:raise ValueError('Choose today or later.')
    if not q.get('offline'):
        out+='<nav class="cash-range" aria-label="Forecast horizon">'
        for days in (30,60,90):
            target=today+timedelta(days=days)
            out+=f'<a href="/?page=outlook&amp;until={target}" aria-current="{str(target==end).lower()}">{days} days</a>'
        out+='</nav>'
    trace={}
    results,missing=project(db,end,trace)
    if not results:out+='<p>Add a dated balance to begin.</p>'
    for key,b,low,d,n,rows in results:
        threshold=b['floor_cents'] or 0
        out+=f'<h3>{h(key)} · {cash(n)} projected</h3><p>{b["date"]} · {h(b["basis"])} {cash(b["cents"])} · Opening today {cash(trace[key][0][1])}</p>'
        out+=cash_chart(key,trace[key],end,threshold,rows)
        if low<threshold:out+=f'<p class=flag>Below floor by {cash(threshold-low)}</p>'
        if rows:out+=table('Date|Item|State|Change|Running balance',rows)
    if missing:out+='<p>No opening balance for '+h(', '.join(sorted(missing)))+'. Review these accounts separately.</p>'
    out+='<p>Charts begin today after earlier activity and outstanding reservations. Lows include debits before credits on the same date. Same-day cleared entries are assumed included in closing observations. Do not duplicate spending as a second movement. Link matching IDs in Cash movements. Card repayments are transfers. Reserves are virtual.</p></article>'
    due=[]
    for r in db.execute("SELECT * FROM recurring WHERE status NOT IN ('Cancelled','Covered','Income estimate','Pending','Deposited','Reconciled')"):
        when=reviews.next_window(r['timing'],today)
        if not when:
            for m in range(1,13):
                if r['timing']=='Annual · '+calendar.month_name[m]:
                    when=date(today.year+int(m<today.month),m,1)
        if when and when<=end:due.append((str(when),r['name'],cash(r['cents']),r['status']))
    due.extend((r['due'],r['name'],cash(r['cents']),'Dated bill') for r in db.execute('SELECT * FROM bills WHERE due<=?',(str(end),)))
    return out+'<article><h3>Cross-check renewals and bills</h3>Reference dates only. Verify each against the calendar above. A renewal and a dated bill can refer to the same payment.'+table('Window|Name|Reference|Source',sorted(due))+'</article>'

def funds(db):
    rows=[]
    today=date.today()
    for r in db.execute('SELECT * FROM funds ORDER BY due'):
        d=date.fromisoformat(r['due'])
        months=max(1,12*(d.year-today.year)+d.month-today.month)
        left=max(0,r['cents']-r['saved_cents'])
        rows.append((r['name'],str(d),cash(left),cash(math.ceil(left/months)),'Funded' if not left else 'Review now' if d<=today else f'{months} deposits'))
    annual=[(r['name'],r['timing'],cash(r['cents']),cash(round(r['cents']/12))) for r in db.execute("SELECT * FROM recurring WHERE timing LIKE 'Annual%' AND status!='Cancelled'")]
    return '<article><h3>Your allocations</h3>'+table('Goal|Due|To go|Per month|Progress',rows)+'<h3>Annual fee estimates · verify before allocating</h3>'+table('Reference|Window|Annual|Annual ÷ 12',annual)+'</article>'

def wealth(db):
    balances=observations(db)
    assets=sum(r['cents'] for r in balances.values())
    liquid=sum(r['cents'] for r in balances.values() if r['kind'] in ('Chequing','Savings'))
    debts={r['account'].lower():r for r in db.execute('SELECT * FROM debts ORDER BY date,id')}
    total=sum(r['cents'] for r in debts.values())
    emergency=get(db,"SELECT sum(saved_cents) FROM funds WHERE kind='Emergency'") or 0
    out='<article><h2>Recorded position</h2><p>Latest observations only, with different dates. Verify missing accounts. Funds and equipment purchase prices are excluded from addition.</p>'
    out+=table('Account|Date|Basis|Value',[(k,r['date'],r['basis'],cash(r['cents'])) for k,r in balances.items()]+[(r['account'],r['date'],'Debt',cash(-r['cents'])) for r in debts.values()])
    out+=f'<p>Assets {cash(assets) if balances else "unknown"} · Debt {cash(total) if debts else "unknown"} · Net {cash(assets-total) if balances and debts else "incomplete"}</p>'
    dates=sorted({d for d, in db.execute('SELECT date FROM accounts UNION SELECT date FROM debts UNION SELECT date FROM balances')})[-24:]
    trend=[]
    for d in dates:
        a=observations(db,d)
        debt={r[0].lower():r[1] for r in db.execute('SELECT account,cents FROM debts WHERE date<=? ORDER BY date',(d,))}
        if a and debt:trend.append((d,len(a),len(debt),cash(sum(x['cents'] for x in a.values())-sum(debt.values()))))
    out+='<details><summary>Net worth history · mixed coverage</summary>'+table('As of|Assets|Debts|Net',reversed(trend))+'</details></article>'
    out+=f"""<article><h2>Income gap</h2><p>Model cash remaining at a change in employment. Current liquid observations total {cash(liquid)}. Enter an estimate for the transition date after all commitments. Emergency allocations total {cash(emergency)} and are already within cash.</p>
    <form id=runway data-emergency="{emergency/100}" onsubmit="return false">
    <label>Starting cash<input type=number step=.01 required></label><label>Monthly essentials including debt<input type=number min=.01 step=.01 required></label>
    <label>New monthly take-home<input type=number min=0 step=.01 value=0 required></label>
    <label>Months between jobs<input type=range min=0 max=12 value=1></label></form><p id=runresult aria-live=polite></p></article>"""
    progress=[]
    for r in debts.values():
        prior=db.execute('SELECT date,cents FROM debts WHERE lower(account)=lower(?) AND date<? ORDER BY date DESC LIMIT 1',(r['account'],r['date'])).fetchone()
        if prior:
            window=(r['account'],prior['date'],r['date'])
            interest=get(db,"SELECT sum(cents) FROM transactions WHERE category='Interest' AND lower(account)=lower(?) AND date>? AND date<=?",window)
            payments=get(db,"SELECT sum(cents) FROM flows WHERE kind='Transfer' AND lower(destination)=lower(?) AND status IN ('Cleared','Reconciled') AND date>? AND date<=?",window)
            progress.append((r['account'],prior['date'],r['date'],cash(prior['cents']-r['cents']),cash(interest),cash(payments)))
    out+='<article><h2>Debt changes</h2><p>Compare the last two statements for each account. Balance reduction includes new charges and fees. Interest and repayments show only matched entries. Dashes mean unknown.</p>'
    out+=table('Debt|From|Through|Net reduction|Interest charged|Transfers paid',progress) if progress else '<p>Add a second balance for a debt to see changes.</p>'
    out+='</article>'
    out+='<article><h2>Debt scenarios</h2><p>Enter APR and fixed monthly payments. Estimates use monthly interest, no new charges or rate changes. Logged interest is separate from observed balance changes.</p>'
    for r in debts.values():
        out+=f"""<h3>{h(r['account'])} · {cash(r['cents'])}</h3><form class=payoff data-owing="{r['cents']/100}" onsubmit="return false"><label>APR %<input required min=0 step=.001 type=number></label><label>Payment<input required type=number min=.01 step=.01></label><label>Extra monthly<input type=number min=0 value=0 step=.01 required></label></form><p aria-live=polite></p>"""
    out+=table('Interest logged|Account|Amount',[(r[0],r[1],cash(r[2])) for r in db.execute("SELECT substr(date,1,7),account,sum(cents) FROM transactions WHERE category='Interest' GROUP BY 1,2 ORDER BY 1 DESC LIMIT 18")])
    return out+"""</article><script>
    (()=>{
    const dollars=n=>n.toLocaleString('en-CA',{style:'currency',currency:'CAD'});
    const vals=f=>[...f.querySelectorAll('input')].map(x=>+x.value);
    let f=document.getElementById('runway');
    f.oninput=()=>{let [a,b,c,d]=vals(f);
      f.nextElementSibling.textContent=d+' months between jobs. '+(f.checkValidity()?'Starting coverage '+(a/b).toFixed(1)+' months · Emergency allocation covers '+(+f.dataset.emergency/b).toFixed(1)+' months · Cash at restart '+dollars(a-d*b)+' · After one working month '+dollars(a-d*b+c-b):'Enter starting cash and expenses.');};f.oninput();
    for(let p of document.querySelectorAll('.payoff'))p.oninput=()=>{
      let [apr,m,x]=vals(p);
      function estimate(payment){let n=+p.dataset.owing,i=0,t=0;
        if(n && payment<=n*apr/1200)return 'payment does not cover interest';
        while(n>0 && t<1200){let fee=n*apr/1200;i+=fee;n+=fee-payment;t++}
        let d=new Date();d.setDate(1);d.setMonth(d.getMonth()+t);
        return n>0?'over 100 years':t+' months · '+d.toLocaleDateString('en-CA',{month:'short',year:'numeric'})+' · '+dollars(i)+' interest'}
      p.nextElementSibling.textContent=p.checkValidity()?'Base '+estimate(m)+' / With extra '+estimate(m+x):'Enter APR and payment.'}
    })()</script>"""

def reconcile_form(db,form):
    out='<article><h3>Settle a reserved expense</h3><p>Only use this for a confirmed payment. If already in Spending, choose its purchase ID. Otherwise create the expense and clear the reservation together. Update the date in Bills separately.</p>'
    rows=list(db.execute("SELECT * FROM flows WHERE status IN ('Planned','Pending') AND kind='Payment' AND category!='' ORDER BY date"))
    if not rows:return out+'No categorized reservations.</article>'
    for r in rows:
        label=h(f"{r['date']} · {r['name']} · {r['account']} · {cash(r['cents'])}")
        out+=f'<details><summary>{label}</summary>'+form('flows')+f'<input type=hidden name=action value=settle><input type=hidden name=movement value="{r["id"]}"><label>Existing matching expense<select name=existing><option value="">Create new entry</option>'
        for tx in db.execute("""SELECT * FROM transactions WHERE category=? AND cents=? AND (account=? OR coalesce(account,'')='')
            AND id NOT IN (SELECT transaction_id FROM flows WHERE transaction_id!='') ORDER BY date DESC LIMIT 15""",(r['category'],r['cents'],r['account'])):
            out+=f'<option value="{h(tx["id"])}">{h(tx["date"])} · {h(tx["description"])} · {h(tx["id"])}</option>'
        out+=f'<option value="manual">Enter another ID below</option></select></label><label>Other ID<input name=manual></label><label>Actual payment date<input type=date name=paid required max="{date.today()}"></label><button>Confirm payment</button></form></details>'
    return out+'</article>'
def settle(app,db,p):
    r=db.execute("SELECT * FROM flows WHERE id=? AND status IN ('Planned','Pending') AND kind='Payment' AND category!=''",(p['movement'],)).fetchone()
    if not r or date.fromisoformat(p['paid'])>date.today():raise ValueError('Check payment and actual date.')
    tx=p.get('existing','')
    if tx=='manual':
        tx=p.get('manual','')
        if not tx:raise ValueError('Enter purchase ID.')
    if tx:
        match=db.execute('SELECT * FROM transactions WHERE id=?',(tx,)).fetchone()
        if not match or match['date']!=p['paid'] or match['cents']!=r['cents'] or match['category']!=r['category'] or match['account'] and match['account']!=r['account']:
            raise ValueError('Purchase must match date, amount, category and account.')
    else:
        if get(db,'SELECT 1 FROM transactions WHERE date=? AND category=? AND cents=?',(p['paid'],r['category'],r['cents'])):raise ValueError('Possible duplicate. Link the existing purchase.')
        tx='payment-'+app.secrets.token_hex(6)
        db.execute('INSERT INTO transactions(id,date,category,description,cents,account) VALUES(?,?,?,?,?,?)',(tx,p['paid'],r['category'],r['name'],r['cents'],r['account']))
    db.execute("UPDATE flows SET date=?,status='Cleared',transaction_id=? WHERE id=?",(p['paid'],tx,r['id']))
