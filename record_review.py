"""Read-only consistency checks for Today. Never infer missing entries."""
from collections import Counter, defaultdict
from datetime import date, timedelta

import daily
import weighins


def check_receipts(db, events):
    receipts = [e for e in events if e['type'] == 'receipt']
    counts = Counter(e['id'] for e in receipts)
    payments = dict(db.execute('SELECT id,cents FROM transactions'))
    links = {r[0] for r in db.execute('SELECT id FROM receipt_links')}
    parts = defaultdict(set)
    owners = Counter()
    for receipt, payment in db.execute('SELECT id,part FROM receipt_parts'):
        parts[receipt].add(payment)
        owners[payment] += 1
    problems = []
    def report(label, ids):
        for key in sorted(ids):
            problems.append(('receipts', f'{label} · {key}'))
    report('Repeated receipt ID', [k for k,v in counts.items() if v>1])
    report('Payment linked to multiple receipts', [k for k,v in owners.items() if v>1])
    report('Payment without receipt', set(parts)-counts.keys())
    report('Link without spending entry', (links | owners.keys()) - payments.keys())
    report('Split missing link', owners.keys()-links)
    # Pre-split installations keep a receipt link with the original transaction ID.
    report('Link without receipt', links-owners.keys()-counts.keys())
    for event in receipts:
        key = event['id']
        refs = parts.get(key) or ({key} if key in links else set())
        if not refs:
            report('Receipt without payment link', [key])
        elif refs <= payments.keys() and event.get('paid_cents') is not None:
            if sum(payments[r] for r in refs) != event['paid_cents']:
                report('Split total differs from receipt', [key])
    return problems


def panel(db, now, events, observations, link):
    first, last = now-timedelta(days=7), now-timedelta(days=1)
    days, weights = weighins.history(db, last, 7)
    records = {r['date']:r for r in db.execute('SELECT * FROM daily WHERE date BETWEEN ? AND ?',
                                               (str(first),str(last)))}
    states = [daily.status(records.get(d),str(now)) for d in days]
    complete = states.count('Complete')
    review = []
    for key, base in observations.items():
        age = (now-date.fromisoformat(base['date'])).days
        if age > 7:
            review.append(('accounts', f'{key} · last balance {age} days ago'))
    for name,stage in db.execute("SELECT name,stage FROM claims WHERE stage!='Reconciled' ORDER BY id"):
        review.append(('claims', f'{name} · {stage} · verify against statement'))
    issues = check_receipts(db,events)
    heading = f'{len(issues)} link issues · ' if issues else ''
    out = ('<details class="panel audit"><summary>Last 7 full days · '
           f'{complete}/7 food diaries complete · {sum(w is not None for w in weights)}/7 weigh-ins'
           f'</summary><p>{first} to {last} · Only complete diaries count in food averages.</p>')
    out += '<div class="coverage-week">'
    for day,status in zip(days,states):
        label = {'No data':'Blank','Incomplete':'Partial','Complete':'Complete'}.get(status,status)
        out += f'<div data-diary="{label}"><b>{date.fromisoformat(day):%a %d}</b><br>{label}</div>'
    out += '</div><p>'+link('daily','Daily check-in')+' · '+link('insights','Health trends')+'</p>'
    out += '<h3>Receipt links</h3>'
    out += ('<ul>'+''.join('<li>'+link(k,v)+'</li>' for k,v in issues)+'</ul>' if issues
            else '<p>No mismatched receipt links found in local records.</p>')
    if review:
        out += '<h3>Check against statements</h3><ul>'+''.join('<li>'+link(k,v)+'</li>' for k,v in review)+'</ul>'
    out += '<p>Read-only checks · Missing dates may be outside your tracking period.</p></details>'
    if issues:
        out = '<p class="flag">'+link('receipts',heading.rstrip(' ·')+' · check before posting')+'</p>'+out
    return out
