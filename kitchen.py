"""Local stock ledger and searchable report. Python 3.9+."""
import json,sys,math,html,os
from pathlib import Path
from datetime import date
from collections import Counter
os.chdir(Path(__file__).resolve().parent)
def load(name):return json.loads(Path(name).read_text())
def save(name,data):
    tmp=Path(name+'.tmp')
    tmp.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n')
    tmp.replace(name)
foods=load('nutrition.json')['foods']
cart=load('cart.json')
book=load('inventory.json')
events=book['events']
def verify(lines):
    assert len(set(i['id'] for i in lines))==len(lines)
    for i in lines:
        assert i['id'] in foods and isinstance(i['packs'],int) and i['packs']>0 and type(i['line_cents'])==int and i['line_cents']>=0
verify(cart['lines'])
for f in foods.values():
    assert f['pack']>0 and f['weekly_use']>=0
    if f['label']:assert f['label']['serving']>0
stock=Counter()
orders=set()
for e in events:
    if e['type']=='receipt':
        assert e['id'] not in orders
        orders.add(e['id'])
        stock.update(e['amounts'])
    else:stock.update({e['id']:e['delta']})
args=sys.argv[1:]
if args and args[0]=='find':
    for k,f in foods.items():
        if ' '.join(args[1:]).casefold() in (k+' '+json.dumps(f,ensure_ascii=False)).casefold():print(k,json.dumps(f,ensure_ascii=False))
    sys.exit()
if args:
    if args[0]=='receive':
        order=load(args[1]);verify(order['lines'])
        if order['status']!='received' or order['id'] in orders or not order['lines']:sys.exit('Use a new confirmed receipt with status received.')
        date.fromisoformat(order['date'])
        amounts={i['id']:i.get('amount',i['packs']*foods[i['id']]['pack']) for i in order['lines']}
        assert all(math.isfinite(v) and v>0 for v in amounts.values())
        events.append(dict(order,type='receipt',amounts=amounts))
        stock.update(amounts);orders.add(order['id'])
    elif args[0]=='batch':
        import supplies
        supplies.batch_events(foods,events,load(args[1]),stock)
    elif args[0] in ('count','use','waste'):
        action,k,q=args[:3];q=float(q)
        assert k in foods and math.isfinite(q) and q>=0
        delta=q-stock[k] if action=='count' else -q
        if delta+stock[k]<0:sys.exit('Insufficient recorded stock. Check the quantity first.')
        events.append(dict(type=action,id=k,date=date.today().isoformat(),delta=delta,unit=foods[k]['unit'],note=' '.join(args[3:])))
        stock[k]+=delta
    else:sys.exit('Commands: receive receipt.json | count/use/waste ID QTY [note] | find TEXT')
    save('inventory.json',book)
preview=bool(cart['lines']) and cart['id'] not in orders
incoming={i['id']:i['packs'] for i in cart['lines']} if preview else {}
total=sum(i['line_cents'] for i in cart['lines'])/100
esc=html.escape
heading='Cart preview' if preview else 'Recorded inventory'
def table(headers,body):
    return '<div><table><thead><tr>'+''.join('<th>'+x+'</th>' for x in headers.split('|'))+'</tr></thead><tbody>'+''.join(body)+'</tbody></table></div>'
def row(k,f,values,flag=False):
    return '<tr data-id="'+esc(k+' '+f.get('sku',''))+'"><td><b>'+esc(f['name'])+'</b><small>'+esc(k+' · '+f.get('sku',''))+'</small></td>'+''.join('<td>'+esc(str(x))+'</td>' for x in values[:-1])+'<td class="'+('flag' if flag else '')+'">'+esc(str(values[-1]))+'</td></tr>'
a=[];b=[];buy=[]
for k,f in sorted(foods.items(),key=lambda x:(x[1]['location'],x[1]['name'])):
    size=f['pack'];w=f['weekly_use'];inc=incoming.get(k,0)*size
    start=stock[k]+inc;end=start-w
    packs=max(0,math.ceil((w-end)/size))
    action='As needed' if not w else 'Short this week' if end<0 else ('Buy '+str(packs)+' next shop') if packs else 'Covers next week'
    if packs:buy.append(k)
    a.append(row(k,f,[f['location'],f['unit'],('≈' if f['estimated_pack'] else '')+str(size),f'{stock[k]:g}' if k in stock else '—',inc,w,f'{end:g}',action],packs))
    label=f.get('label') or {}
    b.append(row(k,f,[str(label['serving'])+' '+label['unit'] if label else '—']+[label.get(key,'—') for key in ['kcal','protein_g','carbs_g','fat_g','fibre_g','sodium_mg']]+[label.get('source','Missing')],label.get('source')!='User label'))
page=f"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Kitchen • {heading}</title>
<style>body{{margin:4% auto;padding:0 4%;max-width:1260px;font:16px/1.45 system-ui;color:#183737;background:#f6f7f2}}h1{{font: bold 40px Georgia;margin:8px 0}}p{{max-width:850px}}nav,small{{color:#23665e}}small{{display:block}}div{{overflow:auto;max-height:66vh;border-radius:10px}}table{{background:white;border-collapse:collapse;width:100%;font-size:14px}}td,th{{padding:11px;text-align:right;border-bottom:1px solid #dde6de;white-space:nowrap}}td:first-child,th:first-child{{text-align:left}}th{{background:#154740;color:white;position:sticky;top:0}}.flag{{background:#fff0d9;color:#893e0e;font-weight:600}}input{{padding:12px;width: min(440px,90%);border:1px solid #689089;border-radius:8px;font:inherit}}a{{color:#165b55}}@media print{{div{{max-height:none;overflow:visible}}td,th{{font-size:8px;padding:3px}}input{{display:none}}}}</style>
<nav>HOME / KITCHEN &nbsp; · &nbsp; <a href="#labels">Nutrition labels ↓</a></nav>
<h1>{heading}</h1>
<strong>{len(foods)} foods · {len(orders)} receipts logged · {len(buy)} projected reorders</strong>
<p>{'Proposed cart $%.2f CAD. No delivery assumed. Incoming quantities appear only in this forecast.'%total if preview else 'Based on logged stock. Rebuild after each update.'} Forecast assumes one full week starting now, then a repeat menu. A negative balance means a shortage. ≈ marks an estimated pack size. Check produce and drained weights before buying.</p>
<input type=search placeholder="Find a food, SKU, location or status" aria-label="Search both tables" oninput="for(const r of document.querySelectorAll('tbody tr'))r.hidden=!(r.textContent+' '+r.dataset.id).toLowerCase().includes(this.value.trim().toLowerCase())">
<h2>Stock &amp; shopping</h2>
{table('Food|Storage|Unit|Pack|Logged|Incoming|Week use|Left|Restock',a)}
<h2 id=labels>Nutrition per serving</h2><p>Macros and fibre in grams. Sodium in mg. A dash means unknown. Check actual packages for allergens and product matches. <a href="#">Back to search ↑</a></p>
{table('Food|Serving|kcal|Protein|Carbs|Fat|Fibre|Sodium|Source',b)}
</html>"""
Path('Kitchen.html').write_text(page)
print(heading,len(foods),'foods. Reorder if repeating:',', '.join(buy))
