"""Cash and spending worksheet. Local edits are previewed and revalidated inside Household's transaction."""
from collections import Counter
from datetime import date,timedelta
from pathlib import Path
from decimal import Decimal
import hashlib,json,io,zipfile,re,base64
from xml.etree import ElementTree as ET
import spending,intake
from organizer import check,h,cash,get,table
IN={'income','pay','payroll','salary'}
BACK={'reimbursement','reimbursements'}
DEBT={'debt payment','debt payments','loan payment','loan payments'}
HEAD=['Date','Type','Description','Category','Subcategory','Account','CAD','Key','Version']
LIMIT=['Month','Category','Limit CAD','Key','Version']
def kind(c,n,name=''):
    if re.fullmatch(r'(?:visa|amex|mastercard|credit card|card) payments?',(name or '').strip(),re.I):return 'Transfer'
    s=c.strip().casefold()
    if s in IN:return 'Income'
    if s in BACK:return 'Reimbursement'
    if s in DEBT:return 'Debt'
    if s in spending.EXCLUDED:return 'Transfer'
    return 'Refund' if n<0 else 'Expense'
def revision(r):
    return 'v'+hashlib.sha256(json.dumps(list(r),ensure_ascii=False).encode()).hexdigest()[:18]
def month_ok(m):
    check(bool(re.fullmatch('[1-9][0-9]{3}-[0-9]{2}',m)),'Use YYYY-MM.')
    date.fromisoformat(m+'-01')
    return m

def rows(db,period):
    out=[];seen=set()
    def add(d,typ,name,c,sub,acct,n,key,editable=False):
        # Positive display values, one explicit direction per row.
        a=[d,typ,name or '',c or '',sub or '',acct or '',intake.amount(abs(n)),key]
        out.append(a+[revision(a) if editable else 'Linked'])
        seen.add((d,n,typ))
    locked={r[0] for tab,col in [('receipt_links','id'),('refund_links','credit'),('refund_links','purchase'),('evidence_links','transaction_id'),('receipt_parts','part'),('flows','transaction_id'),('gear','transaction_id'),('rewards','transaction_id')] for r in db.execute('select '+col+' from '+tab)}
    for r in db.execute("select * from transactions where date like ? and date<=?",(period+'%',str(date.today()))):
        c=r['category'];n=r['cents'];t=kind(c,n,r['description'])
        add(r['date'],t,r['description'],c,r['subcategory'],r['account'],n,'T:'+r['id'],r['id'] not in locked and t in ('Expense','Refund') and n!=0)
    for key,d,acct,name,c,n in db.execute("""SELECT id,date,account,name,category,cents FROM bank_history b WHERE expense=0 AND date LIKE ? AND date<=?
        AND NOT EXISTS(SELECT 1 FROM transactions t WHERE t.id=b.id) ORDER BY date,id""",(period+'%',str(date.today()))):
        add(d,kind(c,n,name),name,c,'',acct,n,'B:'+key)
    unresolved=[]
    for r in db.execute("""SELECT * FROM flows WHERE status IN ('Cleared','Reconciled') AND coalesce(transaction_id,'')='' AND date LIKE ? AND date<=?""",(period+'%',str(date.today()))):
        typ=r['kind']
        if typ=='Payment':
            category=kind(r['category'] or '',r['cents'],r['name'])
            typ=category if category in ('Debt','Transfer') else 'Outflow'
        n=r['cents']*(-1 if typ=='Income' else 1)
        if any(day==r['date'] and val==n and (t==typ or typ=='Outflow') for day,val,t in seen):
            unresolved.append((r['date'],r['name'],cash(n)));continue
        add(r['date'],typ,r['name'],r['category'],'',r['account'],n,'F:'+str(r['id']))
    for r in db.execute("""SELECT * FROM claims WHERE stage IN ('Deposited','Reconciled') AND deposited LIKE ? AND deposited<=?""",(period+'%',str(date.today()))):
        if (r['deposited'],-r['cents'],'Reimbursement') in seen:
            unresolved.append((r['deposited'],r['name'],cash(r['cents'])));continue
        add(r['deposited'],'Reimbursement',r['name'],'Reimbursement','',r['account'],-r['cents'],'C:'+str(r['id']))
    limits=[]
    for key,m,c,n in db.execute('SELECT id,month,category,cents FROM budgets WHERE month LIKE ? ORDER BY month,category',(period+'%',)):
        a=[m,c,intake.amount(n),'L:'+str(key)]
        limits.append(a+[revision(a)])
    return sorted(out,key=lambda a:a[0],reverse=True),limits,unresolved

def totals(items):
    result=Counter()
    for r in items:result[r[1]]+=int(Decimal(r[6])*100)
    result['Spending']=result['Expense']-result['Refund']
    result['Incoming']=result['Income']+result['Reimbursement']
    result['Outgoing']=result['Spending']+result['Debt']+result['Outflow']
    result['Difference']=result['Incoming']-result['Outgoing']
    return result

def change_plan(app,db,records,month):
    month_ok(month)
    current,limits,_=rows(db,month)
    original={r[-2]:r for r in current+limits}
    check(isinstance(records,list) and 0<len(records)<=1000,'Supply 1–1000 rows from one month.')
    seen=set();intended=set();edits=[]
    for row in records:
        check(isinstance(row,list) and len(row) in (5,9) and all(isinstance(v,str) and len(v)<=800 for v in row),'Unexpected worksheet columns.')
        islimit=len(row)==5
        key,rev=row[-2:]
        if key:
            check(key in original and key not in seen,'Missing or duplicate key. Reload the month.')
            seen.add(key);old=original[key]
            check(len(old)==len(row) and rev==old[-1],'Stale export. Reload the month before editing.')
            if old[:-3]==row[:-3] and app.money(old[-3])==app.money(row[-3]):continue
            check(rev!='Linked','Edit linked rows through their source.')
        else:
            check(not rev,'Keep the original key and version.')
            old=None
        day=row[0].strip();n=app.money(row[-3])
        check(day[:7]==month and n>=0,'Use the selected month and positive CAD amounts.')
        rid=key[2:]
        if islimit:
            c=intake.line(row[1])
            check(day==month and (not old or c==old[1]),'Keep the category and month for existing limits.')
            check(c.casefold() not in spending.EXCLUDED,'Use expense categories for limits.')
            unique=('limit',c.casefold())
            check(not get(db,"select 1 from budgets where month=? and lower(category)=lower(?) and id!=?",(month,c,rid or -1)),'This category already has a limit.')
            payload=dict(page='budgets',month=month,category=c,cents=intake.amount(n),record=rid)
            caption=c+' limit'
        else:
            check(n>0 and supplies_day(day)==day,'Use a posted date and a positive CAD amount.')
            _,typ,name,cat,sub,acct,*_=row
            check(typ in ('Expense','Refund','Income'),'Use Expense, Refund or Income.')
            name=intake.line(name);acct=acct.strip()
            check(acct or old and not old[5],'Enter the account alias.')
            if typ=='Income':cat='Income'
            else:
                cat=intake.line(cat)
                check(cat.casefold() not in spending.EXCLUDED,'Use Cash movements for transfers, debt or reimbursements.')
            if old and get(db,'select 1 from bank_history where id=?',(rid,)):
                check([day,typ,acct,n]==[old[0],old[1],old[5],app.money(old[6])],'Imported rows allow classification and description edits only.')
            signed=n if typ=='Expense' else -n
            unique=('edit',key) if key else (day,signed,acct.casefold(),name.casefold())
            if not old or [day,typ,n,acct]!=[old[0],old[1],app.money(old[6]),old[5]]:
                check(not intake.same(db,day,signed,rid,0),'Same amount and date already recorded. Check the source ledger.')
                check(not get(db,"select 1 from flows where date=? and cents=? and status in ('Planned','Pending') and account=?",(day,n,acct)),'Settle this reserved amount in Cash movements.')
            if typ=='Income':
                check(not old,'Add confirmed income as a new row in Cash movements.')
                payload=dict(page='flows',name=name,date=day,kind='Income',account=acct,cents=intake.amount(n),status='Cleared')
            else:
                payload=dict(page='transactions',date=day,record=rid,category=cat,subcategory=sub.strip(),description=name,account=acct,cents=intake.amount(signed))
            caption=typ+' · '+name+' · '+acct+' · '+cat+(' / '+sub if sub else '')
        check(unique not in intended,'Repeated change in this batch.')
        intended.add(unique)
        edits.append((day,caption,old,payload))
    check(len(edits)<=100,'Apply up to 100 changed rows at once.')
    return edits

def supplies_day(d):
    valid=date.fromisoformat(d)
    check(valid<=date.today(),'Use cleared entries only.')
    return valid.isoformat()

def extract(b64,month):
    # Only accept the two explicit editor tabs. Never evaluate formulas, links or macros.
    try:
        data=base64.b64decode(b64,validate=True)
        check(len(data)<=4000000,'Excel file too large.')
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            check(len(z.namelist())<180 and sum(i.file_size for i in z.infolist())<24000000,'Workbook too large.')
            def xml(name):
                b=z.read(name)
                check(b'<!' not in b.upper(),'Unexpected XML declarations.')
                return ET.fromstring(b)
            ss=[''.join(t.itertext()) for t in xml('xl/sharedStrings.xml')] if 'xl/sharedStrings.xml' in z.namelist() else []
            links={r.get('Id'):r.get('Target') for r in xml('xl/_rels/workbook.xml.rels')}
            w=xml('xl/workbook.xml')
            selected=[];tabs=set()
            for s in w.findall('.//{*}sheet'):
                name=s.get('name')
                if name not in ('Edit ledger','Edit limits'):continue
                tabs.add(name);headers=HEAD if name=='Edit ledger' else LIMIT
                target=links[s.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')]
                target=target.lstrip('/')
                if not target.startswith('xl/'):target='xl/'+target
                check(re.fullmatch(r'xl/worksheets/sheet\d+\.xml',target),'Unexpected sheet reference.')
                seen_header=False
                for rr in xml(target).findall('.//{*}sheetData/{*}row'):
                    row=['']*len(headers)
                    for cell in rr.findall('{*}c'):
                        col=cell.get('r','')
                        check(re.fullmatch('[A-I][0-9]+',col) and cell.find('{*}f') is None,'Only literal values in the edit sheets.')
                        v=cell.findtext('{*}v','')
                        if cell.get('t')=='inlineStr':v=''.join(cell.find('{*}is').itertext())
                        if cell.get('t')=='s':v=ss[int(v)]
                        row[ord(col[0])-65]=v
                    if not any(row):continue
                    if not seen_header:check(row==headers,'Keep the edit sheet headers.');seen_header=True;continue
                    if row[0].isdigit() and len(row[0])==5:
                        row[0]=str(date(1899,12,30)+timedelta(days=int(row[0])))[:10 if headers==HEAD else 7]
                    if row[0][:7]==month:selected.append(row)
                check(seen_header,'Edit headers missing.')
            check(len(tabs)==2,'Use a fresh Household Excel export with both edit tabs.')
            return selected
    except (KeyError,IndexError,ET.ParseError,zipfile.BadZipFile,RuntimeError,TypeError,AttributeError) as e:
        raise ValueError('Check the workbook format and keep both edit tabs intact.') from e

def preview(app,db,p):
    month=month_ok(p['month'])
    records=extract(p['xls'],month) if p.get('xls') else json.loads(p['changes'])
    edits=change_plan(app,db,records,month)
    out='<h1>Review '+h(month)+'</h1><p>Only changes in the selected month are included. Removed rows never delete records.</p>'
    out+=table('Date|Change|Before|After',[(d,label,(' · '.join(old[1:-2]) if old else 'New'),v['cents']+' CAD') for d,label,old,v in edits])
    if edits:
        out+=app.form('worksheet')+f'<input type=hidden name=month value="{month}"><input type=hidden name=changes value="{h(json.dumps(records))}"><button name=action value=apply>Save {len(edits)} changes</button></form>'
    else:out+='<p>No changes in this month.</p>'
    return out+f'<p><a href="/?page=worksheet&month={month}">Cancel and return</a></p>'

def render(app,db,q):
    month=month_ok(q.get('month') or app.today()[:7]);offline=q.get('offline')
    items,limits,warnings=rows(db,month)
    total=totals(items)
    closed=month in spending.data(db)['closed']
    out=f'<p>{month} · CAD · '+('Reconciled' if closed else 'Provisional · partial records')+'</p>'
    if not offline:
        out+=f'<form><input type=hidden name=page value=worksheet><label>Month<input type=month name=month value="{month}" required></label><button>View</button><a href="/export?year={month[:4]}">Open {month[:4]} in Excel</a></form>'
    out+='<article class="sheet-summary"><div class=score>'+''.join(f'<div>{title}<b>{cash(total[k]) if items else "—"}</b></div>' for k,title in [('Incoming','Paid in'),('Spending','Net spending'),('Outgoing','Total out'),('Difference','In less out')])+'</div>'
    out+=f'<p>Income {cash(total["Income"])} · Reimbursements {cash(total["Reimbursement"])} · Purchases {cash(total["Expense"])} · Refunds {cash(total["Refund"])} · Debt {cash(total["Debt"])} · Other outflows {cash(total["Outflow"])}</p><p class=muted>Transfers and card payments excluded. Only recorded activity is shown. A difference is not a bank balance. See Cash calendar for upcoming commitments.</p></article>'
    if warnings:out+='<p>Possible overlaps excluded from totals. Review in Cash movements or Reimbursements.</p>'+table('Date|Check|Amount',warnings)
    out+=refunds(app,db,month,offline)
    sums=Counter()
    for r in items:
        if r[1] in ('Expense','Refund'):sums[r[3]]+=app.money(r[6])*(1 if r[1]=='Expense' else -1)
    caps={r[1]:app.money(r[2]) for r in limits}
    if sums or caps:
        out+='<article><h2>Category room</h2>'
        for c in sorted(set(sums)|set(caps),key=lambda x:-sums[x]):
            cap=caps.get(c);used=sums[c];pct=max(0,min(100,100*used/(cap or 1)))
            colour='full' if cap is not None and used>cap else ('used' if cap is not None else 'unplanned')
            room='No limit' if cap is None else cash(cap-used)+' left' if cap>=used else cash(used-cap)+' over'
            out+=f'<div class=category><span>{h(c)} · {cash(used)}</span><strong>{room}</strong>'
            if cap is not None:out+=f'<div class=rail><div class="{colour}" style="width:{pct}%"></div></div>'
            out+='</div>'
        out+='</article>'
    if offline:return out+'<p>Use the running app for editable rows.</p>'
    data=json.dumps([items,limits,HEAD,LIMIT,month,app.today()],ensure_ascii=True).replace('<',r'\u003c')
    return out+"""<article><h2>Edit this month</h2><p>Use positive CAD amounts and choose the direction. Enter posted items only. Linked entries stay with their source. Changes are checked before saving.</p>
    <label>Filter rows <input type=search id=lookup placeholder="Merchant, account or category"></label>
    <div id=grid></div>"""+app.form('worksheet')+f"""<input type=hidden name=month value="{month}"><input type=hidden name=changes id=changes><button name=action value=review id=preview>Preview edits</button><output id=count></output></form></article>
    <article><h2>Bring back Excel changes</h2><p>Use the Edit ledger and Edit limits tabs. Keep keys and versions intact. Add new lines with both blank. Save as .xlsx and select it below. Each preview reads only {month}.</p>"""+app.form('worksheet')+f"""<input type=hidden name=month value="{month}"><input type=file accept=".xlsx" id=xlsx required><input type=hidden name=xls id=xls><button disabled id=readExcel name=action value=review>Preview Excel changes</button></form></article>
    <script id=sheetRows type=application/json>{data}</script><script>"""+Path('ledger.js').read_text()+'</script>'

def possible_purchases(db,credit):
    # No automatic pairing by amount or merchant alone. Support partial refunds.
    if not credit or credit['cents']>=0 or kind(credit['category'],credit['cents'],credit['description'])!='Refund' or not credit['account']:return []
    if get(db,'SELECT 1 FROM refund_links WHERE credit=?',(credit['id'],)):return []
    rows=db.execute("""SELECT t.*,t.cents+coalesce((SELECT sum(c.cents) FROM refund_links l JOIN transactions c ON c.id=l.credit WHERE l.purchase=t.id),0) AS remaining
        FROM transactions t WHERE t.account=? AND t.category=? AND t.date<=? AND t.cents>0
        ORDER BY t.date DESC,t.id""",(credit['account'],credit['category'],credit['date'])).fetchall()
    return [x for x in rows if x['remaining']>=-credit['cents'] and kind(x['category'],x['cents'],x['description'])=='Expense']

def match_refund(db,p):
    c=db.execute("SELECT * FROM transactions WHERE id=? AND date<=?",(p['credit'],str(date.today()))).fetchone()
    check(c and revision(c)==p['credit_version'],'Refund changed. Refresh the month.')
    if p['action']=='unlink_refund':
        check(get(db,'SELECT purchase FROM refund_links WHERE credit=?',(c['id'],))==p.get('purchase'),'That link has changed.')
        db.execute('DELETE FROM refund_links WHERE credit=?',(c['id'],))
        return
    t=next((r for r in possible_purchases(db,c) if revision(r)==p.get('purchase_version')),None)
    check(t,'Check amount, date, category and account. The charge may already be refunded.')
    basis=p.get('basis','').strip()
    check(len(basis)<=420,'Keep the match note short.')
    db.execute('INSERT INTO refund_links(credit,purchase,basis) VALUES (?,?,?)',(c['id'],t['id'],basis))

def paired_rows(db,period):
    # Each purchase appears once in the comparison, including all partial credits.
    pairs={}
    for r in db.execute("""SELECT t.id, t.date, t.description, t.account, t.category, t.cents, c.id, c.date, c.cents, l.basis
        FROM refund_links l JOIN transactions t ON t.id=l.purchase JOIN transactions c ON c.id=l.credit
        ORDER BY t.date DESC,c.date,c.id"""):
        pairs.setdefault(r[0],dict(date=r[1],name=r[2],account=r[3],category=r[4],cost=r[5],parts=[]))['parts'].append(tuple(r[6:]))
    for purchase,item in pairs.items():
        if item['date'].startswith(period) or any(part[1].startswith(period) for part in item['parts']):
            item['refund']=-sum(part[2] for part in item['parts'])
            item['net']=item['cost']-item['refund']
            yield purchase,item

def matched_export(db,year):
    for key,item in paired_rows(db,year+'-'):
        yield (item['name'],item['account'],item['category'],item['date'],item['cost'],
               ', '.join(r[1] for r in item['parts']),item['refund'],item['net'],' / '.join(r[3] for r in item['parts'] if r[3]))

def refunds(app,db,month,offline):
    from reviewbox import hidden
    pairs=list(paired_rows(db,month))
    unmatched=[r for r in db.execute("""SELECT * FROM transactions WHERE cents<0 AND date LIKE ? AND date<=?
               AND id NOT IN (SELECT credit FROM refund_links) ORDER BY date DESC""",(month+'%',app.today()))
               if kind(r['category'],r['cents'],r['description'])=='Refund']
    if not pairs and not unmatched:return ''
    out='<article class=match-box><h2>Purchases &amp; refunds</h2><p>Each entry stays in its own month. The net cost below includes linked credits across months. Matching never adds an expense.</p>'
    def start(c):
        return app.form('worksheet')+hidden('month',month)+hidden('credit',c['id'])+hidden('credit_version',revision(c))
    for key,item in pairs:
        out+='<div><header><b>'+h(item['name'])+'</b><span>'+h(item['account'])+' · '+h(item['category'])+'</span></header>'
        out+='<div class=score>'+''.join(f'<div>{label}<b>{cash(value)}</b></div>' for label,value in [
            ('Paid',item['cost']),('Credited',item['refund']),('Net cost',item['net'])])+'</div>'
        out+='<p>Purchase '+item['date']+' · Credit '+', '.join(h(r[1]) for r in item['parts'])+'</p>'
        for cid,day,amt,note in item['parts']:
            if note:out+='<p class=muted>'+h(note)+'</p>'
            if not offline:
                c=db.execute('SELECT * FROM transactions WHERE id=?',(cid,)).fetchone()
                out+='<details><summary>Manage '+cash(-amt)+' credit</summary>'+start(c)+hidden('purchase',key)+'<button class=quiet name=action value=unlink_refund>Unlink only</button></form></details>'
        out+='</div>'
    for c in unmatched:
        out+='<div><b>'+h(c['description'])+' · '+cash(-c['cents'])+'</b> · '+h(c['date'])+' · '+h(c['account'])+' · Unmatched'
        eligible=possible_purchases(db,c)
        if eligible and not offline:
            out+=start(c)+'<label>Choose the original purchase<select name=purchase_version required><option value="">Check the statement first</option>'
            for t in eligible:
                out+='<option value="'+revision(t)+'">'+h(t['date'])+' · '+h(t['description'])+' · '+cash(t['cents'])+' · Net after credit '+cash(t['remaining']+c['cents'])+'</option>'
            out+='</select></label><button name=action value=match_refund>Link refund</button></form>'
        elif not eligible:out+='<p>Check the original purchase date, account and spending category.</p>'
        out+='</div>'
    return out+'</article>'
