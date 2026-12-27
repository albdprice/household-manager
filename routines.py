"""Local household summaries. Rendering never inserts or modifies records."""
from collections import Counter
from datetime import date, timedelta
from html import escape
from math import isfinite

SCHEMAS = {
    'tasks': dict(task='text', area='text', minutes='number', supplies='text', schedule='text', priority='text', snooze='date', first_due='date', every_days='number', last_done='date', notes='text'),
    'gear': dict(item='text', category='text', location='text', quantity='number',
                 size='text', next_service='date', transaction_id='text', notes='text'),
    'training': dict(activity='text', entry_type='text', date='date', minutes='number', distance_km='number',
                     effort_1_to_10='number', weight_kg='number', notes='text'),
}


def _date(value):
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _number(value):
    try:
        n = float(value)
        return n if isfinite(n) and n >= 0 else None
    except (TypeError, ValueError):
        return None


def _list(title, entries):
    if not entries:
        return ''
    return '<h3>' + title + '</h3><ul>' + ''.join(
        '<li>' + escape(entry) + '</li>' for entry in entries) + '</ul>'


def _schedule(dates, today):
    due, soon, later = [], [], []
    for when, name in sorted(dates):
        days = (when - today).days
        if days <= 0:
            due.append(name + (' · today' if not days else f' · overdue since {when}'))
        elif days <= 7:
            soon.append(f'{name} · {when}')
        else:
            later.append(f'{name} · {when}')
    html = _list('Due now', due) + _list('Next seven days', soon)
    if later:
        html += '<details><summary>Later (' + str(len(later)) + ')</summary>'
        html += _list('Upcoming dates', later) + '</details>'
    return html


def _tasks(rows, today):
    dates, pending = [], []
    for row in rows:
        name = str(row['task']) + (' · ' + row['area'] if row['area'] else '')
        last, days = _date(row['last_done']), _number(row['every_days'])
        if not last or last > today or not days or not days.is_integer() or days > (date.max - last).days:
            pending.append(name)
        else:
            dates.append((last + timedelta(days=int(days)), name))
    html = '<article><h2>Cleaning schedule</h2>'
    if not rows:
        html += ('<p>Try a daily kitchen reset, weekly laundry and a monthly fridge clean. '
                 'Choose a pace that fits your week.</p>')
    html += ('<p>Enter the interval in whole days. After each clean, update Last done on the '
             'same record. The next date moves with it.</p>')
    html += _schedule(dates, today)
    html += _list('Check the interval or add a past or current completion date', pending)
    return html + '</article>'


def _gear(rows, today):
    html = '<article><h2>Clothing &amp; equipment</h2>'
    if not rows:
        html += ('<p>Start with your swim kit, bike tools or meal prep containers. '
                 'Record where each item lives and add a size or service date when useful.</p>')
    html += ('<p>Use the same transaction ID as the purchase in Finance. '
             'After maintenance, move Next service to the next planned date.</p>')
    dates, empty, locations = [], [], Counter()
    for row in rows:
        name = str(row['item'])
        place = row['location']
        if place:
            locations[place] += 1
            name += ' · ' + place
        if _number(row['quantity']) == 0:
            empty.append(name)
        elif _date(row['next_service']):
            dates.append((_date(row['next_service']), name))
    html += _schedule(dates, today) + _list('Out of stock', sorted(empty))
    html += _list('Records by location', [f'{loc} · {n}' for loc, n in locations.most_common()])
    return html + '</article>'


def _training(rows, today, db):
    import weighins
    start = today - timedelta(days=6)
    html = f'<article><h2>Training from {start} to {today}</h2>'
    recent, planned = [], []
    for row in rows:
        when = _date(row['date'])
        if not when:
            continue
        if when > today or row['entry_type']=='Planned':
            planned.append((when, row['activity']))
            continue
        if when >= start and (_number(row['minutes']) or _number(row['distance_km'])):
            recent.append(row)
    if recent:
        totals = []
        for field, unit in [('minutes', 'min'), ('distance_km', 'km')]:
            values = [_number(row[field]) for row in recent]
            if any(v is not None for v in values):
                totals.append(f'{sum(v or 0 for v in values):g} {unit}')
        days = len({row['date'] for row in recent})
        sessions = '1 session' if len(recent) == 1 else f'{len(recent)} sessions'
        active = '1 active day' if days == 1 else f'{days} active days'
        html += f'<p><strong>{sessions} · {active} · ' + ' · '.join(totals) + '</strong></p>'
        counts = Counter(row['activity'] for row in recent)
        html += _list('Sessions by activity', [f'{name} · {n}' for name, n in counts.most_common()])
    else:
        html += '<p>No sessions with a duration or distance logged in this window.</p>'
    last_day = db.execute("""
        SELECT max(date) FROM (
            SELECT date FROM daily WHERE weight_kg>0
            UNION ALL SELECT date FROM training WHERE weight_kg>0 AND coalesce(entry_type,'Completed')='Completed'
        ) WHERE date<=?
    """, (str(today),)).fetchone()[0]
    if last_day:
        _, values = weighins.history(db, date.fromisoformat(last_day), 1)
        _, trend = weighins.history(db, today, 14)
        html += f'<p>Latest weight · {weighins.number(values[0])} kg on {last_day} · {weighins.summary(trend)}</p>'
    html += _list('Planned sessions', [f'{when} · {name}' for when, name in sorted(planned)])
    html += ('<p>Log a swim, ride or walk with its date and actual minutes or kilometres. '
             'Use 1 for easy effort and 10 for maximal effort. Record weight on Today or in Daily check-in. '
             'Only recorded values contribute to totals.</p>'
             '<p>Leave duration and distance blank for planned sessions until completed. '
             'Update the original entry afterwards.</p>')
    return html + '</article>'


def render(db, key):
    """Return an escaped HTML summary for a supported section."""
    view = {'tasks': _tasks, 'gear': _gear, 'training': _training}[key]
    rows = db.execute(f'SELECT * FROM "{key}" ORDER BY id').fetchall()
    if key == 'training':
        return _training(rows, date.today(), db)
    return view(rows, date.today())
