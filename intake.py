"""Local, idempotent evidence intake. Never treat mail as a bank deposit or proof of delivery."""
import re,json,hashlib
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from organizer import check,get,h,cash,table
import dashboard,supplies

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS evidence(
        ref TEXT PRIMARY KEY, kind TEXT, day TEXT, label TEXT, amount INTEGER,
        result TEXT, inbox_id INTEGER, application_id INTEGER, receipt TEXT)""")

def norm(x):return re.sub(r'[^a-z0-9]','',str(x).casefold())
def amount(c):return f'{c/100:.2f}'
def cents(c):
    check(type(c)==int and 0<=c<10**11,'Expected nonnegative integer cents.')
    return c
def line(s):
    check(isinstance(s,str) and 0<len(s.strip())<=200 and not re.search(r'[\x00-\x1f]',s),'Use a short, single-line label.')
    return s.strip()
def same(db,day,n,skip='',window=4):
    # Each bank source ID may also have an expense row. Preserve its identity once.
    start=date.fromisoformat(day)
    times=(str(start-timedelta(days=window)),str(start+timedelta(days=window)))
    out={}
    for table_,field in [('transactions','description'),('bank_history','name')]:
        for key,label,account,category in db.execute(f"SELECT id,{field},account,category FROM {table_} WHERE cents=? AND date BETWEEN ? AND ?",(n,*times)):
            if key!=skip:out.setdefault(key,' · '.join(x for x in [label,account,category] if x))
    for key,label in db.execute("""SELECT id,name FROM flows WHERE status in ('Cleared','Reconciled') 
          and coalesce(transaction_id,'')='' and date between ? and ? and (case when kind='Income' then -cents else cents end)=?""",(*times,n)):
        out['flow-'+str(key)]=label
    if n<0:
        for key,label in db.execute("SELECT id,name FROM claims WHERE stage in ('Deposited','Reconciled') AND deposited BETWEEN ? AND ? AND cents=?",(*times,-n)):
            out['claim-'+str(key)]=label
    return out

def receipt(db,doc):
    foods,events=supplies.load()
    pending=json.loads(Path('cart.json').read_text())
    order=line(doc['order_id']); day=supplies.actual(doc['day'])
    check(doc.get('currency')=='CAD' and doc.get('final') is True,'Only a final CAD receipt can be reconciled.')
    paid=cents(doc['paid_cents'])
    check(re.fullmatch(r'[A-Za-z0-9._-]{1,90}',order),'Verify the store order number.')
    if (db.execute('SELECT 1 FROM receipt_parts WHERE id=? OR part=?',(order,order)).fetchone()
        or db.execute('SELECT 1 FROM receipt_links WHERE id=?',(order,)).fetchone()
        or any(e.get('type')=='receipt' and e['id']==order for e in events)):
        return None,'Already recorded · '+order,[]
    p=dict(page='receipts',order_id=order,date=day,paid=amount(paid),store='PC Express',account='')
    compare=[];seen=set();tot=0;issues=[]
    planned={r['id']:r for r in pending['lines']} if not any(e.get('type')=='receipt' and e['id']==pending['id'] for e in events) else {}
    for i,row in enumerate(doc['lines']):
        sku=line(row['sku']); cost=cents(row['line_cents']); packs=row['packs']
        check(type(packs)==int and packs>0,'Check pack counts.')
        tot+=cost
        try:k=supplies.match(foods,sku)
        except ValueError:
            issues.append('Unmatched '+sku);compare.append((sku,'No exact match',packs,cash(cost),'Review'));continue
        f=foods[k]
        if k in seen:issues.append('Combine repeated lines for '+k)
        seen.add(k); prev=planned.get(k)
        compare.append((k,prev['packs'] if prev else 'Extra',packs,cash(cost),cash(cost-prev['line_cents']) if prev else '—'))
        if row.get('amount') is not None:
            check(row.get('unit')==f['unit'],'Incorrect stock unit for '+k)
            p['qty_'+str(i)]=str(supplies.number(row['amount']))
        elif f.get('estimated_pack'):issues.append('Check amount for '+k)
        p['item_'+str(i)]=k;p['packs_'+str(i)]=str(packs);p['cost_'+str(i)]=amount(cost)
    for k,r in planned.items():
        if k not in seen:compare.append((k,r['packs'],'—','—','Not matched'))
    for group in ('Groceries','Household'):
        n=doc.get(group+'_adjustment_cents',0)
        check(type(n)==int,'Use signed adjustments in cents.')
        p[group]=amount(n);tot+=n
    if paid!=tot:issues.append('Payment mismatch '+cash(paid-tot))
    if not seen:issues.append('No matched products')
    matches=same(db,day,paid)
    if matches:issues.append('Possible existing payment · '+', '.join(matches))
    for key, in db.execute('SELECT id FROM receipt_parts GROUP BY id'):
        if db.execute('''SELECT 1 FROM transactions t JOIN receipt_parts rp ON t.id=rp.part WHERE rp.id=? 
            AND abs(julianday(t.date)-julianday(?))<=4 GROUP BY rp.id HAVING sum(t.cents)=?''',(key,day,paid)).fetchone():
            issues.append('Check mixed receipt '+key)
    return (None if issues else p),(' / '.join(issues) or 'Balanced · check items and delivery'),compare

def record(app,db,row):
    ref=line(row['ref'])
    check(re.fullmatch(r'(gmail|job|pc):[a-zA-Z0-9._-]{4,150}',ref),'Invalid source ID.')
    if db.execute('SELECT 1 FROM evidence WHERE ref=?',(ref,)).fetchone():return
    day=supplies.actual(row['day']);kind=row['kind'];label=line(row['label'])
    check(kind in ('paid','renewal','refund','claim','receipt','applied','lead','career','invoice'),'Unknown evidence type.')
    n=cents(row['cents']) if row.get('cents') is not None else None
    if n is not None:check(row.get('currency')=='CAD','Only use verified CAD figures.')
    due=row.get('due','')
    if due:due=date.fromisoformat(due).isoformat()
    role_id=None;inbox=None;raw=None;note='Needs review'
    if kind in ('applied','lead','career'):
        employer=line(row['employer']); role=line(row['role'])
        rows=[r for r in db.execute('select * from applications') if norm(r['employer'])==norm(employer) and norm(r['role'])==norm(role)]
        if rows:
            role_id=rows[0]['id']
            note='Matched application · '+rows[0]['stage']
            if kind=='applied' and rows[0]['stage'] in ('Preparing','Interested'):note='Review receipt of application'
        elif kind in ('applied','lead'):
            stage='Applied' if kind=='applied' else 'Interested'
            url=row.get('url','')
            if url:check(url.startswith('https://') and len(url)<700 and not re.search(r'[\s<>]',url),'Use a public employer posting URL.')
            app._update(db,dict(page='applications',employer=employer,role=role,stage=stage,
                next_action='Review role and fit' if kind=='lead' else 'Watch for a reply',
                notes=day+' · '+ref+(' · '+url if url else '')))
            role_id=get(db,'select last_insert_rowid()')
            note='Tracked · '+stage
        else:note='Review application match'
        if kind=='career':note='Review correspondence'
    elif kind=='receipt':
        row=dict(row)
        cleaned={k:row[k] for k in ('order_id','day','currency','final','paid_cents','Groceries_adjustment_cents','Household_adjustment_cents') if k in row}
        cleaned['lines']=[{k:x[k] for k in ('sku','line_cents','packs','unit','amount') if k in x} for x in row['lines']]
        raw=json.dumps(cleaned,allow_nan=False)
        n=cleaned['paid_cents']
        p,note,_=receipt(db,cleaned)
        for item in db.execute('select receipt from evidence where receipt is not null'):
            if json.loads(item[0])['order_id']==cleaned['order_id']:
                note='Review revised order · '+cleaned['order_id'];raw=None;break
    else:
        matches=same(db,day,-n if kind in ('claim','refund') else n) if n is not None else {}
        if matches:note='Possible match · '+', '.join(matches)
        if kind in ('claim','refund'):
            existing=[r[0] for r in db.execute('select name from claims where cents=?',(n,))]
            note+=' · '+('check '+', '.join(existing) if existing else 'verify bank posting')
        if kind=='renewal':note='Verify renewal or cancellation'
    if not (note.startswith(('Tracked','Matched application','Already recorded')) or
            kind in ('paid','invoice') and note.startswith('Possible match') and len(matches)==1 and not due):
        app._update(db,dict(page='inbox',kind='Receipt' if raw else 'Note',item=label,due=due,
            amount_cents=amount(n) if n is not None else '',category=kind,status='Open',notes=ref+' · '+day+' · '+note))
        inbox=get(db,'select last_insert_rowid()')
    db.execute('INSERT INTO evidence VALUES(?,?,?,?,?,?,?,?,?)',(ref,kind,day,label,n,note,inbox,role_id,raw))

def accept(app,db,p):
    r=db.execute("""select e.* from evidence e join inbox i on i.id=e.inbox_id
        where ref=? and i.status='Open' and receipt is not null""",(p['ref'],)).fetchone()
    check(r and p.get('confirmed')=='yes','Check delivery and the open receipt.')
    fields,msg,_=receipt(db,json.loads(r['receipt']))
    check(fields is not None,msg)
    fields.update(confirmed='yes',account=line(p['account']))
    supplies.update(app,db,fields)
    db.execute("update inbox set status='Done' where id=?",(r['inbox_id'],))
    db.execute("update evidence set result='Received and linked' where ref=?",(p['ref'],))

def panel(db,offline,form):
    out='<p>Evidence stays separate from money and stock. Review the Inbox before posting a charge or clearing a reimbursement.</p>'
    rows=[]
    for r in db.execute('''select e.*,i.item,i.status,t.date as tx_date,t.account as tx_account,t.description as tx_label
              from evidence e left join inbox i on i.id=e.inbox_id left join evidence_links l on l.ref=e.ref
              left join transactions t on t.id=l.transaction_id order by e.day desc,e.rowid desc'''):
        link=h(r['item'] or r['label'])
        status=r['result']
        if r['tx_date']:
            status='Matched · '+' · '.join(x for x in (r['tx_date'],r['tx_account'],r['tx_label']) if x)
        elif r['status'] in ('Done','Dismissed'):status='Reviewed'
        elif status.startswith('Possible match'):status='Check the date and merchant against your statement'
        if r['kind'] in ('paid','invoice','claim','refund') and r['amount'] and r['status']=='Open':
            credit=r['kind'] in ('refund','claim')
            candidates=same(db,r['day'],-r['amount'] if credit else r['amount'],window=4)
            if credit:
                for source,col in [('transactions','description'),('bank_history','name')]:
                    for ident,reason in db.execute(f'SELECT id,{col} FROM {source} WHERE date>? AND date<=? AND cents=?',
                            (r['day'],str(min(date.today(),date.fromisoformat(r['day'])+timedelta(days=90))),-r['amount'])):
                        candidates[ident]=reason
            if candidates:status='Possible match · '+' / '.join(v or 'Check statement' for v in candidates.values())
        if not offline:
            if r['application_id']:link=f'<a href="/?page=applications&edit={r["application_id"]}">{link}</a>'
            if r['inbox_id']:link+=f' · <a href="/?page=inbox&edit={r["inbox_id"]}">Edit details</a>'
            if r['ref'].startswith('gmail:'):link+=f' · <a rel="noreferrer" target="_blank" href="https://mail.google.com/mail/u/0/#all/{h(r["ref"][6:])}">Gmail</a>'
        rows.append('<tr><td>'+h(r['day'])+'</td><td>'+link+'</td><td>'+cash(r['amount'])+'</td><td>'+h(status)+' '+h(r['status'])+'</td></tr>')
        if r['receipt'] and r['status']=='Open' and not offline:
            f,msg,comparison=receipt(db,json.loads(r['receipt']))
            out+='<article><h2>'+h(r['label'])+'</h2><p>'+h(msg)+'</p>'+table('Item|Cart packs|Receipt packs|Paid|Price difference',comparison)
            if f:
                out+=form('receipts')+'<input type=hidden name=ref value="'+h(r['ref'])+'"><label>Account alias<input name=account required></label><label><input type=checkbox name=confirmed value=yes required> Delivery, units and adjustments checked</label><button name=action value=accept_pc>Record '+cash(r['amount'])+' once</button></form>'
            else:out+='<p>Resolve unmatched items or payments in Mixed receipts before entering this shop.</p>'
            out+='</article>'
    out+='<div class=scroll><table><thead><tr><th>Date</th><th>Source</th><th>CAD</th><th>Review</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table></div>'
    out+='<article><h2>Health imports</h2><p>Open Import Health.command on your Mac. Drop in an Apple Health ZIP, export.xml or Garmin CSV. Review the changes before saving. Existing logged values are preserved.</p></article>'
    return out
