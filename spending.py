"""Spending history is derived solely from actual ledger entries."""
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
from html import escape
import planning

EXCLUDED={'income','pay','payroll','salary','transfer','transfers','internal transfer','internal transfers',
          'card payment','card payments','credit card payment','credit card payments','debt payment',
          'debt payments','loan payment','loan payments','savings','investments','investment',
          'reimbursement','reimbursements','opening balance','balance transfer'}

def subcategory(category,description,account,manual=None):
    if manual and manual.strip():return manual.strip()
    cat=category.strip().casefold()
    desc=(description or '').strip()
    account=(account or '').strip()
    if cat in ('interest','card fees','bank fees','insurance'):
        if cat=='interest' and desc and account:return account+' · '+desc
        return account or desc or 'Other'
    if cat in ('subscriptions','digital purchases','telecom','groceries','household','dining out','transport','coaching','software'):
        return desc.split(' · ')[0][:65] or 'Other'
    return 'Other'

def data(db,now=None):
    now=now or date.today()
    current=str(now)[:7]
    notes={title.strip():(body or '').strip().casefold() for title,body in db.execute(
        "SELECT title,details FROM notes WHERE lower(trim(topic))='month close' AND title IS NOT NULL ORDER BY id")}
    closed=sorted(k for k,v in notes.items() if k<current and v.startswith('reconciled'))
    totals=defaultdict(int)
    for d,cat,desc,acct,manual,cents in db.execute(
            "SELECT date,category,description,account,subcategory,cents FROM transactions WHERE date<=? ORDER BY date",(str(now),)):
        if cat.strip().casefold() in EXCLUDED:continue
        sub=subcategory(cat,desc,acct,manual)
        totals[(d,cat,sub)]+=cents
    return dict(current=current,day=now.day,closed=closed,rows=[[d,c,s,n] for (d,c,s),n in totals.items()],
                colours={c:planning.colour(c) for _,c,_ in totals})

def panel(view,month='',offline=False):
    dest='#money' if offline else '/?page=monthly'+('&amp;month='+escape(month) if month else '')+'#expense-history'
    jump='' if view=='monthly' else f'<a href="{dest}">Open monthly finances</a>'
    if view=='today':
        jump+=' <a href="'+('#outlook' if offline else '/?page=outlook')+'">Cash calendar</a>'
    anchor=' id="expense-history"' if view=='monthly' else ''
    return f"""<article class="expense-chart" data-spending="{view}" data-month="{escape(month)}"{anchor}>
    <div class="habithead"><h2>Spending trends</h2>{jump}</div>
    <div class="trend-body"><noscript>Enable JavaScript for interactive comparisons. Review Spending for recorded amounts.</noscript></div></article>"""

def script(db):
    # A script element never receives raw ledger markup or unescaped HTML.
    payload=json.dumps(data(db),ensure_ascii=True,separators=(',',':')).replace('<',r'\u003c')
    return '<script type="application/json" id="expense-data">'+payload+'</script><script>'+Path('spending.js').read_text()+'</script>'
