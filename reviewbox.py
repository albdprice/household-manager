"""Inbox controls. A review decision never inserts a financial transaction."""
import json,hashlib
from datetime import date
from organizer import h,check,get,select,OPTIONS,cash
import intake

def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS evidence_links(
        ref TEXT PRIMARY KEY, transaction_id TEXT NOT NULL UNIQUE)""")
    db.execute("""CREATE TABLE IF NOT EXISTS refund_links(
        credit TEXT PRIMARY KEY, purchase TEXT NOT NULL, basis TEXT NOT NULL DEFAULT '')""")

def version(row):
    return hashlib.sha256(json.dumps(list(row)).encode()).hexdigest()[:24]

def hidden(k,v):
    return f'<input type=hidden name="{h(k)}" value="{h(v)}">'

def candidate_rows(db,e):
    if not e or e['kind'] not in ('paid','invoice','refund') or not e['amount']:return []
    credit=e['kind']=='refund'
    return db.execute("""SELECT * FROM transactions t WHERE cents=? AND date<=?
        AND julianday(date)-julianday(?) BETWEEN -4 AND ?
        AND NOT EXISTS (SELECT 1 FROM evidence_links l WHERE l.transaction_id=t.id)
        ORDER BY abs(julianday(date)-julianday(?)),date""",
        (-e['amount'] if credit else e['amount'],str(date.today()),e['day'],90 if credit else 4,e['day'])).fetchall()

def action(app,db,p):
    r=db.execute("SELECT * FROM inbox WHERE id=?",(p['record'],)).fetchone()
    check(r and p.get('version')==version(r),'This item changed. Reopen it before saving.')
    cmd=p['action']
    e=db.execute("SELECT * FROM evidence WHERE inbox_id=?",(r['id'],)).fetchone()
    if cmd=='save_item':
        # Save through the same schema, including explicit blanks and all retained fields.
        check(p.get('status') in OPTIONS['inbox','status'] and p.get('kind') in OPTIONS['inbox','kind'],'Check type and status.')
        check(not e or p['kind']!='Expense','Use a verified transaction for mail. Link a recorded charge instead.')
        app._update(db,p)
        return
    if cmd=='match_item':
        check(r['status']=='Open' and e and not get(db,'SELECT 1 FROM evidence_links WHERE ref=?',(e['ref'],)),'Already reviewed.')
        tx=next((t for t in candidate_rows(db,e) if t['id']==p.get('tx')),None)
        check(tx and version(tx)==p.get('tx_version'),'Check the current card entry and try again.')
        check(r['amount_cents']==e['amount'],'Check the original amount against the receipt.')
        db.execute('INSERT INTO evidence_links VALUES (?,?)',(e['ref'],tx['id']))
        db.execute("UPDATE evidence SET result='Matched to recorded activity' WHERE ref=?",(e['ref'],))
        status='Done'
    elif cmd=='unlink_item':
        check(e and get(db,'SELECT 1 FROM evidence_links WHERE ref=?',(e['ref'],)),'No current link.')
        db.execute('DELETE FROM evidence_links WHERE ref=?',(e['ref'],))
        db.execute("UPDATE evidence SET result='Check statement' WHERE ref=?",(e['ref'],))
        status='Open'
    else:
        status={'finish':'Done','dismiss':'Dismissed','reopen':'Open'}[cmd]
        check((r['status']=='Open')!=(status=='Open'),'Already reviewed. Refresh the page.')
    db.execute('UPDATE inbox SET status=? WHERE id=?',(status,r['id']))

def editor(form,r=None):
    def val(k):return r[k] if r else ''
    out=form('inbox')
    if r:out+=hidden('record',r['id'])+hidden('version',version(r))
    amount=intake.amount(r['amount_cents']) if r and r['amount_cents'] is not None else ''
    out+=f'<label class=wide>Item<input name=item value="{h(val("item"))}" required></label>'
    out+=select('kind',OPTIONS['inbox','kind'],val('kind'),'Type')
    out+=f'<label>Due date<input type=date name=due value="{h(val("due"))}"></label>'
    out+=f'<label>Amount (CAD)<input name=amount_cents type=number min=0 step=.01 value="{amount}"></label>'
    out+=f'<label>Category<input name=category value="{h(val("category"))}"></label>'
    out+=select('status',OPTIONS['inbox','status'],val('status'))
    out+=f'<label class=wide>Notes<textarea name=notes rows=3>{h(val("notes"))}</textarea></label>'
    out+=('<button name=action value=save_item>Save changes</button>' if r else '<button>Add to Inbox</button>')
    return out+'<a href="/?page=inbox">Cancel</a></form>'

def card(db,r,form,editing):
    rid=r['id']
    opened=r['status']=='Open'
    e=db.execute('SELECT * FROM evidence WHERE inbox_id=?',(rid,)).fetchone()
    link=db.execute('SELECT t.* FROM evidence_links l JOIN transactions t ON t.id=l.transaction_id WHERE l.ref=?',(e['ref'],)).fetchone() if e else None
    source='Gmail' if e and e['ref'].startswith('gmail:') else r['kind']
    controls=hidden('record',rid)+hidden('version',version(r))
    out=f'<article id="item-{rid}" class="review-card"><header><h3>{h(r["item"])}</h3>'
    if r['amount_cents'] is not None:out+='<strong>'+cash(r['amount_cents'])+'</strong>'
    out+='</header><div class="review-meta">'+h(' · '.join(filter(None,[r['status'],r['category'] or source,'Due '+r['due'] if r['due'] else '',e['day'] if e else ''])))
    if source=='Gmail':
        out+=f' · <a target="_blank" rel="noreferrer" href="https://mail.google.com/mail/u/0/#all/{h(e["ref"][6:])}">Open email</a>'
    out+='</div>'
    note=r['notes'] or ''
    if e and note.startswith(e['ref']+' · '):
        note={'refund':'Check for a credit on the card. Match it to the original purchase in Money sheet.',
              'paid':'Check the receipt against the card. Select an existing charge below when available.',
              'career':'Check the role and update Applications if needed.'}.get(e['kind'],'Review the source before closing this item.')
    if note:out+='<p>'+h(note)+'</p>'
    if link:
        out+=f'<p>Linked to {h(link["account"])} · {h(link["date"])} · {h(link["description"])} · <a href="/?page=worksheet&month={link["date"][:7]}">Money sheet</a></p>'
    elif opened and e:
        if e['kind']=='career':out+='<p><a href="/?page=applications">Open Applications</a></p>'
        elif e['kind']=='receipt':out+='<p><a href="/?page=evidence">Review received items</a></p>'
        matches=candidate_rows(db,e)
        if matches:
            out+='<details><summary>Check matching amounts ('+str(len(matches))+')</summary><p>Verify the merchant, account and date. Linking closes this item without adding a transaction.</p>'
            for tx in matches:
                out+=form('inbox')+controls+hidden('tx',tx['id'])+hidden('tx_version',version(tx))
                out+='<span>'+h(tx['date'])+' · '+h(tx['account'])+' · '+h(tx['description'])+' · '+cash(tx['cents'])+'</span><button name=action value=match_item>Link &amp; close</button></form>'
            out+='</details>'
    out+='<details class=edit-item'+(' open' if editing else '')+'><summary>Edit details</summary>'+editor(form,r)+'</details>'
    out+=form('inbox')+controls
    if opened:out+='<button name=action value=finish>Mark done</button><button class=quiet name=action value=dismiss>Dismiss</button>'
    else:out+='<button class=quiet name=action value=reopen>Reopen</button>'
    if link:out+='<button class=quiet name=action value=unlink_item>Unlink &amp; review</button>'
    out+='</form>'
    if opened and r['kind']=='Expense' and not e:
        out+='<details><summary>Record a separate expense</summary><p>Use the actual amount only after payment. Check existing records first.</p>'
        out+=form('inbox')+hidden('entry',rid)+hidden('version',version(r))
        out+=f'<label>Paid on<input type=date required name=date max="{date.today()}"></label><label>Account<input name=account required></label><label>Category<input name=category required value="{h(r["category"])}"></label><label>Paid CAD<input name=cents required type=number min=.01 step=.01></label><button name=action value=post>Confirm separate expense</button></form></details>'
    if opened and r['kind'] in ('Stock','Receipt') and not e:
        out+='<a href="/?page='+('stock' if r['kind']=='Stock' else 'receipts')+'">Open ledger</a>'
    return out+'</article>'

def render(db,q,form):
    import organizer
    rows=db.execute("SELECT * FROM inbox ORDER BY (due='' OR due IS NULL),due,id DESC").fetchall()
    selected=next((r for r in rows if str(r['id'])==q.get('edit')),None)
    out='<div class=inbox-review><p>Use <b>Edit details</b> to change an item. Mark done and Dismiss only change its status. Neither moves money.</p>'
    if selected:out+=card(db,selected,form,True)
    elif q.get('edit'):out+='<p role=status>That item is no longer available.</p>'
    out+='<details class=panel><summary>Add an item</summary>'+editor(form)+'</details>'
    out+='<details class=panel'+(' open' if q.get('capture') else '')+'><summary>Capture several items</summary>'+organizer.inbox_capture(db,q,form)+'</details>'
    out+='<label>Search Inbox<input type=search placeholder="Item, due date or category" oninput="for(const node of this.closest(\'.inbox-review\').querySelectorAll(\'.review-card\'))node.hidden=!node.textContent.toLowerCase().includes(this.value.toLowerCase())"></label>'
    for opened in (True,False):
        items=[r for r in rows if (r['status']=='Open')==opened and r is not selected]
        if opened:out+='<h2>Open · '+str(len(items))+'</h2>'
        else:out+='<details class=panel><summary>Done &amp; dismissed · '+str(len(items))+'</summary>'
        out+=''.join(card(db,r,form,False) for r in items)
        if not opened:out+='</details>'
    return out+'</div>'
