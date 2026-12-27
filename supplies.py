"""One authoritative event stream for kitchen and household stock."""
import json, math, re, statistics, secrets
from collections import defaultdict,Counter
from pathlib import Path
from datetime import date,timedelta
from organizer import h, cash, check, get, table, select, settings
import daily, meals, safeguards

def number(v,zero=False):
    n=float(v)
    check(math.isfinite(n) and (n>=0 if zero else n>0) and n<1e9,'Check quantity.')
    return n
def actual(v):
    d=date.fromisoformat(v)
    check(d<=date.today(),'Use an actual date.')
    return d.isoformat()
def load():
    return json.loads(Path('nutrition.json').read_text())['foods'],json.loads(Path('inventory.json').read_text())['events']
def barcode(f):return str(f.get('barcode') or '')
def match(foods,k):
    k=k.strip()
    if k in foods:return k
    found=[i for i,f in foods.items() if k and k in (barcode(f),str(f.get('sku','')),f['name'])]
    check(len(found)==1,'Choose a unique product ID or barcode. Check '+k)
    return found[0]
def replay(events):
    lots=defaultdict(list)
    prices=defaultdict(list)
    openings=defaultdict(list)
    for i,e in enumerate(events):
        day=e['date']
        if e['type']=='receipt':
            for l in e['lines']:
                k=l['id']
                q=e['amounts'][k]
                lots[k].append(dict(ref=str(i),date=day,qty=q,order=e['id'],best=l.get('best',''),expiry=l.get('expiry',''),location=l.get('location','')))
                prices[k].append((day,l['line_cents']/q,q/l['packs'],e.get('store',''),l['line_cents'],q))
        elif e['type'] in ('open','mark'):
            k=e['id']
            lot=next(a for a in lots[k] if a['ref']==e['ref'])
            if e['type']=='open':
                lot['opened']=day
                openings[k].append(day)
            for f in ('best','expiry','location'):
                if e.get(f):lot[f]=e[f]
        else:
            k=e['id']
            if e['delta']>=0:lots[k].append(dict(ref=str(i),date=day,qty=e['delta'],order='Count'))
            else:
                left=-e['delta']
                for a in sorted(lots[k],key=lambda a:(a['ref']!=e.get('ref'),a['date'])):
                    use=min(a['qty'],left)
                    left-=use;a['qty']-=use
                check(left<.00001,'A stock event exceeds the recorded balance.')
    for rows in prices.values():rows.sort(key=lambda a:a[0])
    return lots,prices,openings

def batch_events(foods,events,items,stock):
    """Called by kitchen.py. Validate the entire batch before persisting."""
    lots,_,_=replay(events)
    for item in items:
        k=item['id'];action=item['type']
        check(k in foods and action in ('use','waste','open','mark'),'Check product and action.')
        q=number(item.get('qty',0),True)
        if 'ref' in item:
            chosen=next((r for r in lots[k] if r['ref']==item['ref'] and r['qty']>0),None)
            check(chosen and chosen['qty']>=q,'Check remaining lot quantity.')
            chosen['qty']-=q
        if action in ('open','mark'):check('ref' in item and not q,'Select a lot.')
        else:check(0<q<=stock[k],'Insufficient stock for '+k)
        stock[k]-=q
        events.append(dict(item,date=str(date.today()),unit=foods[k]['unit'],delta=-q))

def call(app,action,obj):
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        file=Path(d)/'data.json'
        file.write_text(json.dumps(obj,allow_nan=False))
        app.run(action,str(file))

def product(app,p,foods):
    data=app.read('nutrition')
    k=p['product'].strip()
    check(re.fullmatch('[a-zA-Z0-9_-]{1,60}',k),'Use a short product ID with letters, digits or dashes.')
    old=foods.get(k,{})
    check(not old or p.get('editing')==k,'Load the existing product before editing.')
    check(not p.get('editing') or p['editing']==k,'Keep the original ID.')
    code=p.get('barcode','').strip()
    check(not code or (code not in foods and not any(barcode(f)==code and i!=k for i,f in foods.items())),'Barcode already assigned.')
    unit=p['unit'].strip()
    check(unit and p['name'].strip() and (not old or old['unit']==unit),'Use a name and keep the stock unit unchanged.')
    f=dict(old,name=p['name'].strip(),location=p['location'],unit=unit,pack=number(p['pack']),brand=p.get('brand',''),barcode=code,
        weekly_use=number(p.get('weekly_use',0),True),minimum=number(p.get('minimum',0),True),group=p['group'],estimated_pack=bool(p.get('estimated_pack')),label=old.get('label'))
    check(p['group'] in ('Groceries','Household'),'Choose a product group.')
    if p.get('verified'):
        label={j:number(p[j],True) for j in daily.NUTRIENTS if p.get(j)}
        check(label and p['group']=='Groceries','Enter a verified food label.')
        f['label']=dict(label,serving=number(p['serving']),unit=unit,source='User label',date=str(date.today()))
    data['foods'][k]=f
    safeguards.atomic('nutrition.json',json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False).encode())
    app.run()

def receipt(app,db,p,foods):
    check(p.get('confirmed')=='yes','Verify delivery first.')
    order=p['order_id'].strip(); paid=app.money(p['paid']); day=actual(p['date'])
    check(order and paid>=0 and p['store'].strip(),'Enter a receipt ID, store and amount.')
    parts=Counter();lines=[]
    for index in sorted(n[5:] for n in p if n.startswith('item_') and p[n].strip()):
        k=match(foods,p['item_'+index]);f=foods[k]
        packs=int(p.get('packs_'+index,1))
        amount=number(p.get('qty_'+index,packs*f['pack']))
        cents=app.money(p['cost_'+index])
        check(cents>=0 and packs>0 and k not in {l['id'] for l in lines},'Combine identical items and verify prices.')
        group=f.get('group','Groceries')
        parts[group]+=cents
        line=dict(id=k,amount=amount,packs=packs,line_cents=cents)
        for key in ('best','expiry'):
            if p.get(key+'_'+index):line[key]=date.fromisoformat(p[key+'_'+index]).isoformat()
        lines.append(line)
    check(lines,'Add a received product.')
    for group in ('Groceries','Household'):
        adjust=app.money(p.get(group,'0'))
        if adjust:parts[group]+=adjust
    check(sum(parts.values())==paid and min(parts.values())>=0,'Line totals and adjustments must match the payment exactly.')
    check(not db.execute("SELECT id FROM transactions WHERE id IN (?,?)",(order,order+'-split')).fetchone(),'Already recorded.')
    duplicate=get(db,"SELECT id FROM transactions WHERE date=? AND lower(description)=lower(?) GROUP BY date,description HAVING sum(cents)=?",(day,p['store'],paid))
    if duplicate and not p.get('distinct'):raise ValueError('Possible duplicate. Check Spending and confirm a distinct shop.')
    call(app,'receive',dict(lines=lines,store=p['store'].strip(),account=p.get('account','').strip(),currency='CAD',status='received',date=day,id=order,paid_cents=paid,parts=dict(parts)))
    app.sync(db)

def add_food(db,title,nutrients,qty):
    day=str(date.today())
    row=db.execute('SELECT * FROM daily WHERE date=?',(day,)).fetchone()
    check(not row or row['nutrition_status']!='Complete','Reopen today’s food diary first or use stock only.')
    check(nutrients,'Enter diary totals directly, or use stock only.')
    if not row:db.execute('INSERT INTO daily(date) VALUES(?)',(day,))
    for k in daily.NUTRIENTS:
        if nutrients.get(k) is not None:
            db.execute(f'UPDATE daily SET {k}=round(coalesce({k},0)+?,3) WHERE date=?',(nutrients[k]*qty,day))
    missing=[daily.NUTRIENTS[k][0] for k in daily.NUTRIENTS if nutrients.get(k) is None]
    note=f' · {qty:g} × {title}'+(' · Missing '+', '.join(missing) if missing else '')
    db.execute("UPDATE daily SET notes=coalesce(notes,'')||?,nutrition_status='In progress' WHERE date=?",(note,day))

def label_values(f):
    label=f.get('label') or {}
    if label.get('unit')!=f['unit'] or label.get('source')!='User label':return {}
    return {k:label[k]/label['serving'] for k in daily.NUTRIENTS if label.get(k) is not None}

def cook(app,db,p,foods,events):
    title=p['title'].strip()
    fridge=int(p.get('fridge',0));freezer=int(p.get('freezer',0));count=fridge+freezer
    check(title and min(fridge,freezer)>=0 and count and p.get('confirmed')=='yes','Check portions and ingredients.')
    best=date.fromisoformat(p['best']).isoformat() if p.get('best') else ''
    used=Counter()
    for item in p['ingredients'].splitlines():
        if item.strip():
            key,amount=item.rsplit(None,1)
            k=match(foods,key)
            check(foods[k].get('group')!='Household','Use food only.')
            used[k]+=number(amount)
    check(used,'Enter the ingredients actually used.')
    _,prices,_=replay(events)
    price=round(sum(prices[k][-1][1]*q for k,q in used.items())) if all(prices[k] for k in used) else None
    labels={k:label_values(foods[k]) for k in used}
    nutrients={j:sum(labels[k][j]*q for k,q in used.items())/count for j in daily.NUTRIENTS if all(j in labels[k] for k in used)}
    call(app,'batch',[dict(type='use',id=k,qty=q,note=title) for k,q in used.items()])
    db.execute('INSERT INTO prepared(title,cooked,fridge,freezer,best,nutrients,cost,ingredients) VALUES(?,?,?,?,?,?,?,?)',(title,str(date.today()),fridge,freezer,best,json.dumps(nutrients),price,p['ingredients']))
    db.execute("INSERT INTO portions(batch,date,action,qty,title) VALUES(last_insert_rowid(),?,'Cooked',?,?)",(str(date.today()),count,title))

def update(app,db,p):
    k=p['page'];action=p.get('action')
    foods,events=load()
    if k=='products':product(app,p,foods)
    elif k=='receipts':receipt(app,db,p,foods)
    elif k=='stock':
        ref=p['ref']
        item=dict(id=p['product'],type=action,ref=ref)
        if action in ('open','mark'):
            for f in ('best','expiry'):
                if p.get(f):item[f]=date.fromisoformat(p[f]).isoformat()
            item['location']=p.get('location','')
        else:item['qty']=number(p['qty'])
        call(app,'batch',[item])
    elif k=='templates':
        r=dict(db.execute('SELECT * FROM templates WHERE id=?',(p['meal'],)).fetchone())
        qty=number(p['qty'])
        add_food(db,r['name'],{k:r[k] for k in daily.NUTRIENTS},qty)
        db.execute("INSERT INTO portions(date,action,qty,title) VALUES(?,'Shortcut',?,?)",(str(date.today()),qty,r['name']))
    elif action=='cook':cook(app,db,p,foods,events)
    else:
        key=p['source'];qty=int(p['qty'])
        check(key in ('fridge','freezer') and action in ('Move','Eat & log','Stock only','Discard'),'Choose an action.')
        r=db.execute('SELECT * FROM prepared WHERE id=?',(p['batch'],)).fetchone()
        check(r and 0<qty<=r[key],'Review remaining portions.')
        if action=='Eat & log':add_food(db,r['title'],json.loads(r['nutrients']),qty)
        other='freezer' if key=='fridge' else 'fridge'
        db.execute(f'UPDATE prepared SET {key}={key}-?,{other}={other}+? WHERE id=?',(qty,qty if action=='Move' else 0,r['id']))
        db.execute('INSERT INTO portions(batch,date,action,qty,title) VALUES(?,?,?,?,?)',(r['id'],str(date.today()),action+' · '+key,qty,r['title']))

def field(k,title=None,value='',t='text',extra=''):
    return f'<label>{h(title or k.replace("_"," ").capitalize())}<input name="{h(k)}" type={t} value="{h(value)}" {extra}></label>'
def num(k,title=None,value='',extra=''):
    return field(k,title,value,'number','min=0 step=any '+extra)
def product_list(foods):
    return '<datalist id=productsList>'+''.join(f'<option value="{h(k)}">{h(f["name"])} · {h(f["unit"])} · {h(barcode(f))}</option>' for k,f in foods.items())+'</datalist>'
SCAN="""<label>Barcode photo<input type=file accept="image/*" capture=environment onchange="scanHousehold(this)"></label><output></output>"""
SCRIPT="""<script>
async function scanHousehold(input){
 let message=input.parentElement.nextElementSibling;
 try{
   if(!input.files.length)return;
   let photo=await createImageBitmap(input.files[0]);
   let codes=await new BarcodeDetector().detect(photo);photo.close();
   if(!codes.length)throw Error();
   input.closest('.scan').querySelector('input').value=codes[0].rawValue;
   message.textContent='Check code before saving';
 }catch(e){message.textContent='Could not scan here. Type the barcode or product ID.'}
}
</script>"""
def catalogue(foods,q,form):
    out='<p>Search existing IDs before adding products. Barcode photos are processed locally on supported browsers. Enter the code manually if needed.</p>'
    if not q.get('offline'):
        out+=product_list(foods)+'<form class=scan>'+field('lookup','Product or barcode',q.get('lookup',''),extra='list=productsList')+SCAN+'<input type=hidden name=page value=products><button>Find or add</button></form>'+SCRIPT
        key=q.get('lookup','')
        try:k=match(foods,key)
        except ValueError:k=''
        f=foods.get(k,{})
        out+='<article><h3>'+('Edit product' if f else 'Register product')+'</h3>'+form('products')
        if f:out+=f'<input type=hidden name=editing value="{h(k)}">'
        out+=field('product','Stable ID',k,extra='required '+('readonly' if f else ''))+field('name',value=f.get('name',''),extra='required')+field('brand',value=f.get('brand',''))+field('barcode','Barcode / UPC',barcode(f) or (key if key.isdigit() and not k else ''))
        out+=select('group',['Groceries','Household'],f.get('group'))+field('location',value=f.get('location',''),extra='required')+field('unit','Stock unit (g, mL, each)',f.get('unit',''),extra='required')
        for name,label in [('pack','Units per pack'),('minimum','Minimum on hand'),('weekly_use','Weekly usage plan')]:out+=num(name,label,f.get(name,''),'required' if name=='pack' else '')
        out+='<label><input type=checkbox name=estimated_pack '+('checked' if f.get('estimated_pack') else '')+'> Estimated pack</label>'
        lab=f.get('label') or {}
        out+='<details class=wide><summary>Package label · same unit as stock</summary><p>Tick only when replacing the label. Enter all known fields. Blank means unknown.</p><div class=cards>'+num('serving','Serving size',lab.get('serving',''))+''.join(num(j,name+' ('+unit+')',lab.get(j,'')) for j,(name,unit) in daily.NUTRIENTS.items())+'</div><label><input type=checkbox name=verified> Replace with verified label</label></details><button>Save product</button></form></article>'
    rows=[]
    for k,f in foods.items():
        lab=f.get('label') or {}
        def nutrients(scale):
            return ' · '.join(f'{name} {lab[j]*scale:g} {unit}' for j,(name,unit) in daily.NUTRIENTS.items() if lab.get(j) is not None)
        rows.append((k,f['name'],f.get('brand'),barcode(f),f['location'],str(f['pack'])+' '+f['unit'],lab.get('source','—'),nutrients(1),nutrients(100/lab['serving']) if lab.get('unit')=='g' else '—'))
    return out+'<input type=search placeholder="Find product" oninput="for(const r of this.nextElementSibling.querySelectorAll(\'tbody tr\'))r.hidden=!r.textContent.toLowerCase().includes(this.value.toLowerCase())">'+table('ID|Name|Brand|Code|Location|Pack|Source|Serving nutrients|Per 100 g',rows)
def receive(foods,events,q,form):
    rows=[(e['date'],e['store'],e['id'],len(e['lines']),cash(e.get('paid_cents'))) for e in reversed(events) if e['type']=='receipt']
    out='<p>Use one delivery form per purchase. Register missing products first. Enter the receipt ID from the store or use the original cart ID for that delivery. Split adjustments include tax, fees and negative discounts.</p>'
    if not q.get('offline'):
        cart=json.loads(Path('cart.json').read_text())
        out+=f'<p>Original cart · {h(cart["id"])}</p>'+SCRIPT+product_list(foods)+form('receipts')+field('order_id','Receipt ID',extra='required')+field('date','Received',str(date.today()),'date','required')+field('store',extra='required')+field('account','Account alias')
        out+='<div class=wide id=lines><article class="scan cards">'+field('item_0','Product ID or barcode',extra='list=productsList required')+SCAN+num('packs_0','Packs',1,'required')+num('qty_0','Total units if different')+num('cost_0','Line CAD','','required')+field('best_0','Best before',t='date')+field('expiry_0','Expiry',t='date')+'<button type=button onclick="if(this.parentElement.parentElement.children.length>1)this.parentElement.remove()">Remove</button></article></div>'
        out+="""<button type=button onclick="let b=document.getElementById('lines'),r=b.firstElementChild.cloneNode(true),id=++window.lineNo;for(const i of r.querySelectorAll('input')){i.name=i.name.replace(/_[0-9]+$/,'_'+id);i.value=i.name.startsWith('packs')?1:''}r.querySelector('output').textContent='';b.append(r)">Add line</button><script>window.lineNo=0</script>"""
        out+=field('Groceries','Food adjustments',0,'number','step=.01')+field('Household','Supply adjustments',0,'number','step=.01')+num('paid','Final payment CAD','','required')+'<label><input type=checkbox name=distinct> Separate same-day shop</label><label><input type=checkbox name=confirmed value=yes required> Received and checked</label><button>Record receipt</button></form>'
    return out+table('Date|Store|ID|Lines|Paid',rows)
def stock_view(foods,events,q,form):
    lots,prices,openings=replay(events)
    out='<p>Stock changes use the oldest purchase first unless you select a lot below. Open records a package start without reducing stock. Use or discard a finished package once. Count in Kitchen to reset a balance.</p>'
    active=sorted([(a.get('expiry') or a.get('best') or '9999',k,a) for k,items in lots.items() for a in items if a['qty']>0],key=lambda r:(r[0],r[2]['date']))
    for _,k,a in active:
        f=foods[k]
        out+=f"""<article><h3>{h(f['name'])} · {a['qty']:g} {h(f['unit'])}</h3><p>{h(a['order'])} · {a['date']} · {h(a.get('location') or f['location'])} · Last opened {h(a.get('opened','—'))} · Best before {a.get('best') or '—'} · Expiry {a.get('expiry') or '—'}</p>"""
        if not q.get('offline'):
            out+=form('stock')+f'<input type=hidden name=product value="{h(k)}"><input type=hidden name=ref value="{a["ref"]}">'+select('action',['mark','open','use','waste'])+num('qty','Units used / discarded')+field('location','Change location')+field('best','Best before',t='date')+field('expiry','Expiry',t='date')+'<button>Update lot</button></form>'
        out+='</article>'
    return out if active else out+'<article>No positive lots recorded. Counts and confirmed receipts create stock.</article>'

def shopping(db,foods,events):
    lots,prices,openings=replay(events)
    hold=settings(db)[1] or settings(db)[0] in ('Travel','Moving','Temporary accommodation')
    rows=[];history=[];soon=[];changes=[]
    for k,f in foods.items():
        observed=k in lots
        qty=sum(l['qty'] for l in lots[k])
        dates=[date.fromisoformat(d) for d in sorted(openings[k])]
        gaps=[(y-x).days for x,y in zip(dates,dates[1:]) if y>x]
        interval=statistics.mean(gaps) if gaps else None
        weekly=f['weekly_use'] or (7*f['pack']/interval if interval else 0)
        need=max(f.get('minimum',0),weekly)
        days=qty*7/weekly if weekly else None
        enough=max(need,2*weekly)
        if not observed or hold:status='Paused' if hold else 'Count first'
        elif not need:status='No minimum'
        elif qty<need:status='Must buy'
        elif qty<enough:status='Buy on sale'
        else:status='Do not buy'
        packs=math.ceil(max(0,enough-qty)/f['pack']) if observed and not hold else None
        price=prices[k]
        cost=price[-1][1] if price else None
        rows.append((status,f['name'],f"{qty:g} {f['unit']}" if observed else '—',f'{days:.1f}' if days is not None and observed else '—',packs,cash(cost*f['pack']*packs) if cost is not None and packs else '—',f'{interval:.1f} d' if interval else '—'))
        for a in lots[k]:
            best=a.get('expiry') or a.get('best')
            if best and a['qty']>0 and best<=str(date.today()+timedelta(days=7)):soon.append((best,f['name'],k))
        if not price:continue
        nutrients=label_values(f)
        def per(n,q):return cash(cost*q/nutrients[n]) if nutrients.get(n) else '—'
        unit=f['unit']; scale=100 if unit in ('mL','g') else 1
        avg=statistics.mean(v[1] for v in price)
        change=100*(cost/price[0][1]-1) if price[0][1] and len(price)>1 else None
        if change is not None:changes.append(change)
        size='Smaller pack' if len(price)>1 and price[-1][2]<price[-2][2] else ''
        history.append((f['name'],price[-1][0],price[-1][3],str(scale)+' '+unit,cash(cost*scale),cash(min(v[1] for v in price)*scale),cash(avg*scale),f'{change:+.1f}%' if change is not None else '—',size,per('protein_g',100),per('kcal',1000)))
    out='<article><h2>Use first</h2>'+(''.join(f'<p>{d} · {h(name)} · '+h(', '.join(title for _,title,ids,*_ in meals.RECIPES if k in ids.split()) or 'Review label')+'</p>' for d,name,k in sorted(soon)) or 'No recorded dates in the next seven days.')+'</article>'
    order=['Must buy','Buy on sale','Do not buy','Count first','No minimum','Paused']
    out+=('<p>Shopping recommendations paused. Resume in Household mode after checking stock.</p>' if hold else '')+'<p>Buy enough for two planned weeks or your minimum. Opening intervals estimate use only when no weekly rate is set. Prices exclude order adjustments and pending carts.</p>'
    out+=table('Decision|Item|Stock|Days|Packs|Estimate|Open interval',sorted(rows,key=lambda r:(order.index(r[0]),r[1])))
    out+='<h2>Unit price history</h2><p>'+ (f'Mean first-to-latest change across {len(changes)} comparable products · {statistics.mean(changes):+.1f}%' if changes else 'Two purchases of the same item are needed for a comparison.')+'</p>'
    out+=table('Item|Latest|Store|Basis|Now|Low|Mean|Change|Size|100 g protein|1,000 kcal',history)
    out+='<details><summary>All purchase prices</summary>'+table('Date|Item|Store|Pack|Line|Per unit CAD',sorted([(d,k,shop,size,cash(total),f'{rate/100:.5f}') for k,items in prices.items() for d,rate,size,shop,total,q in items],reverse=True))+'</details>'
    return out+"""<article><h3>Bulk comparison</h3><form onsubmit="return false" oninput="let [a,b,c,d]=[...this.querySelectorAll('input')].map(n=>+n.value);this.nextElementSibling.textContent=b>0&&d>0&&this.checkValidity()?'Savings over equivalent regular packs · CAD '+(a*d/b-c).toFixed(2):'Enter all prices and comparable quantities'">"""+''.join(num(k,label,'','required') for k,label in zip('abcd',['Regular CAD','Units','Bulk CAD','Bulk units']))+'</form><p aria-live=polite></p></article>'

def portions(db,q,form):
    out='<p>Confirm actual ingredients in stock units. Cooking deducts raw stock once. Eating a portion never deducts ingredients again. Use Stock only if your food diary already includes the meal. Move switches between fridge and freezer.</p>'
    foods,events=load()
    if not q.get('offline'):
        out+='<article><h3>Record a cooked batch</h3>'+form('batches')+'<input type=hidden name=action value=cook>'+field('title','Meal',extra='required')+num('fridge','Fridge portions',0)+num('freezer','Frozen portions',0)+field('best','Review date',t='date')
        out+='<label class=wide>Ingredients · one ID and quantity per line<textarea required name=ingredients rows=5 placeholder="rice 700"></textarea></label><label><input type=checkbox name=confirmed value=yes required> Cooked and verified</label><button>Record batch</button></form>'
        out+='<details><summary>Stock units and Week 1 starting quantities</summary>'+table('ID|Unit|Product',[(k,f['unit'],f['name']) for k,f in foods.items() if f.get('group')!='Household'])
        for _,title,keys,split,_ in meals.RECIPES:
            defaults='\n'.join(f"{i} {foods[i]['weekly_use']*split.get(i,1):g}" for i in keys.split() if foods[i]['weekly_use'])
            out+=f'<p>{h(title)} · seven portions · review quantities and seasonings</p><pre>{h(defaults)}</pre>'
        out+='</details></article>'
    for r in db.execute('SELECT * FROM prepared WHERE fridge+freezer>0 ORDER BY cooked,id'):
        count=get(db,"SELECT qty FROM portions WHERE batch=? AND action='Cooked'",(r['id'],))
        label=json.loads(r['nutrients'])
        cost=cash(r['cost']/count if r['cost'] is not None and count else None)
        out+=f"""<article><h3>{h(r['title'])} · {r['cooked']}</h3>Fridge {r['fridge']} · Freezer {r['freezer']} · Review {r['best'] or '—'} · Latest price estimate {cost} per portion<p>Verified per portion · """+(' · '.join(f'{daily.NUTRIENTS[k][0]} {v:.1f} {daily.NUTRIENTS[k][1]}' for k,v in label.items()) or 'Missing ingredient labels')+'</p>'
        if not q.get('offline'):
            out+=form('batches')+f'<input type=hidden name=batch value="{r["id"]}">'+select('source',['fridge','freezer'])+select('action',['Stock only','Eat & log','Move','Discard'])+num('qty','Portions',1,'required')+'<button>Update portions</button></form>'
        out+='</article>'
    return out+table('Date|Meal|Action|Servings',db.execute('SELECT date,title,action,qty FROM portions ORDER BY id DESC LIMIT 60'))

def shortcuts(db,q,form):
    out='<article><h3>Log a familiar meal</h3><p>Only use this when today’s diary excludes the meal. Adds the nutrients supplied, without changing raw stock. Replace partial totals at check-in.</p>'
    for r in db.execute('SELECT * FROM templates'):
        out+=f'<p>{h(r["name"])} · {r["kcal"]:g} kcal · {h(r["session"])}</p>'
        if not q.get('offline'):
            out+=form('templates')+f'<input type=hidden name=meal value="{r["id"]}"><input type=hidden name=action value=log>'+num('qty','Servings',1,'required')+'<button>Add to today</button></form>'
    return out+'</article>'
def plan(db):
    out='<article><h3>Training and meals · next seven days</h3>'
    for r in db.execute('SELECT * FROM sessions WHERE date BETWEEN ? AND ? ORDER BY date',(str(date.today()),str(date.today()+timedelta(days=6)))):
        names=[t[0] for t in db.execute("SELECT name FROM templates WHERE session IN ('Any',?) ORDER BY session='Any'",(r['session'],))]
        out+=f'<p>{r["date"]} · {h(r["activity"])} · {h(r["session"])} · {h(", ".join(names) or "Choose a meal shortcut")}</p>'
        if r['session'] in ('Long','Hard','Race'):out+='<p>Confirm timing and fuel with your coach. Pack planned snacks and bottles the evening before.</p>'
    return out+'<p>Add coach sessions under Training plan. Tag meal shortcuts by session type. Suggestions never log intake.</p></article>'
