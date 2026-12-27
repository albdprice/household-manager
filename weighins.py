"""One observation per calendar day, in kilograms. No goal or calorie adjustments."""
from datetime import date, timedelta
from math import ceil, floor, isfinite, log10
from statistics import mean


def history(db, end, days):
    """Daily entries take precedence over all completed training weights for that day."""
    dates = [str(end - timedelta(days=i)) for i in reversed(range(days))]
    bounds = (dates[0], dates[-1])
    training = dict(db.execute("""
        SELECT date, avg(weight_kg) FROM training WHERE date BETWEEN ? AND ?
        AND coalesce(entry_type,'Completed')='Completed' AND weight_kg>0 GROUP BY date
    """, bounds))
    logged = dict(db.execute("""
        SELECT date, weight_kg FROM daily WHERE date BETWEEN ? AND ? AND weight_kg>0
    """, bounds))
    return dates, [logged.get(day, training.get(day)) for day in dates]


def validate(kg):
    if not isfinite(kg) or not 0 < kg < 1e10:
        raise ValueError('Enter a positive weight in kg.')


def check_saved(current, p):
    if 'weight_saved' in p and p['weight_saved'] != ('' if current is None else str(current)):
        raise ValueError('Weight changed elsewhere. Reopen the day to check the saved weight.')


def save_today(db, p, today):
    if p['date'] != str(today):
        raise ValueError('The day changed. Open Daily check-in to log a past weight.')
    current = db.execute('SELECT weight_kg FROM daily WHERE date=?', (p['date'],)).fetchone()
    check_saved(current[0] if current else None, p)
    try:
        kg = float(p['weight_kg'])
    except (ValueError, TypeError, KeyError):
        raise ValueError('Enter a weight in kg before saving.') from None
    validate(kg)
    db.execute("""INSERT INTO daily(date,weight_kg,nutrition_status) VALUES(?,?,'No data')
        ON CONFLICT(date) DO UPDATE SET weight_kg=excluded.weight_kg""", (p['date'], kg))


def number(kg):
    return '—' if kg is None else f'{kg:.2f}'.removesuffix('0')


def rolling(data, days):
    known = [v for v in data[-days:] if v is not None]
    return (mean(known) if len(known) >= 2 else None), len(known)


def week(data):
    return rolling(data, 7)


def summary(data):
    current, count = week(data)
    previous, prior_count = week(data[:-7])
    if not count:
        return 'No weigh-ins this week'
    if current is None:
        return '1 of 7 days · average after 2'
    result = f'7-day average {number(current)} kg · {count}/7 days'
    if min(count, prior_count) >= 4:
        delta = round(current - previous, 2)
        change = f'{delta:+.2f} kg' if delta else 'No change'
        result += f' · {change} vs previous 7 days ({prior_count}/7)'
    return result


def quick(db, today, row, offline, form):
    _, values = history(db, today, 14)
    saved = row['weight_kg'] if row else None
    value = number(values[-1]) + ' kg' if values[-1] is not None else 'Not logged'
    source = '<span class="muted">From training</span>' if saved is None and values[-1] else ''
    tile = f'<div><a href="#weight-trend">Weight</a><b>{value}</b>{source}</div>'
    note = '<span class="weight-summary">' + summary(values) + '</span>'
    if offline:
        return tile, '<p>' + note + '</p>'
    baseline = '' if saved is None else str(saved)
    button = 'Update weight' if saved is not None else 'Save weight'
    inputs = f"""<input type="hidden" name="action" value="weigh">
        <input type="hidden" name="date" value="{today}">
        <input type="hidden" name="weight_saved" value="{baseline}">
        <label for="today-kg">Weight (kg)</label>
        <input id="today-kg" name="weight_kg" type="number" step="any" inputmode="decimal"
         value="{baseline}" autocomplete="off" required>
        <button>{button}</button>{note}"""
    return tile, '<div class="weigh">'+form('daily')+inputs+'</form></div>'


def chart(dates, weights, days):
    """Show the observed range, leaving missing measurements blank and breaking the line."""
    samples = []
    for i in range(len(dates)-days, len(dates)):
        kg = weights[i]
        avg, count = week(weights[max(0, i-6):i+1])
        longer, logged = rolling(weights[max(0, i-27):i+1], 28)
        samples.append((dates[i], kg, avg if kg is not None else None, count,
                        longer if kg is not None else None, logged))
    known = [kg for _, kg, *_ in samples if kg is not None]
    if not known:
        return ('<div class="weight-chart"><b>Weight (kg)</b>'
                f'<p class="muted">No weigh-ins in the last {days} days. Save a weight on Today or in Daily check-in.</p></div>')

    # Rounded ticks, with a minimum 1 kg vertical range even for a flat series.
    scale = known + [value for sample in samples for value in (sample[2], sample[4]) if value is not None]
    low, high = min(scale), max(scale)
    raw = max(1, (high-low)*1.15)/4
    base = 10**floor(log10(raw))
    step = next(x*base for x in (1, 2, 2.5, 5, 10) if x*base >= raw)
    first = max(0, floor(min(low-step*.15, (low+high)/2-2*step)/step))
    last = max(first+4, ceil((high+step*.15)/step))
    def y(kg):
        return round(145 - (kg/step-first)*125/(last-first), 2)
    out = [f'<div class="weight-chart"><b>Weight (kg)</b> · {len(known)}/{days} days logged',
           '<div class="weight-key"><span>Daily weight</span><span>7-day average</span><span>28-day average</span></div>',
           f'<svg role="img" aria-label="Weight in kilograms and trailing 7-day and 28-day averages over {days} days" viewBox="0 0 490 182">']
    for index in range(first, last+1):
        level = index*step
        pos = y(level)
        out.append(f'<path d="M58 {pos}h415" stroke="#dae5df"/><text x="51" y="{pos+5}" text-anchor="end">{number(level)}</text>')
    dots, table = [], []
    previous = long_previous = None
    for i, (day, kg, avg, count, longer, logged) in enumerate(samples):
        x = round(65 + 401*i/(days-1), 2)
        if i in (0, (days-1)//2, days-1):
            label = date.fromisoformat(day).strftime('%b %d')
            out.append(f'<text x="{max(76,min(456,x))}" y="172" text-anchor="middle">{label}</text>')
        if kg is not None:
            dots.append(f'<circle cx="{x}" cy="{y(kg)}" r="4" fill="#146358" stroke="white"><title>{day} · {number(kg)} kg</title></circle>')
        if avg is not None:
            point = f'{x} {y(avg)}'
            if previous:
                out.append(f'<path d="M{previous}L{point}" stroke="#c55e15" stroke-width="2.8"/>')
            dots.append(f'<circle cx="{x}" cy="{y(avg)}" r="2.6" fill="#c55e15"><title>{day} · 7-day average {number(avg)} kg · {count}/7 days</title></circle>')
            previous = point
        else:
            previous = None
        if longer is not None:
            point = f'{x} {y(longer)}'
            if long_previous:
                out.append(f'<path d="M{long_previous}L{point}" stroke="#5b4ca1" stroke-width="2" stroke-dasharray="5 4"/>')
            dots.append(f'<circle cx="{x}" cy="{y(longer)}" r="1.7" fill="#5b4ca1"><title>{day} · 28-day average {number(longer)} kg · {logged}/28 days</title></circle>')
            long_previous = point
        else:
            long_previous = None
        table.append(f'<tr><td>{day}</td><td>{number(kg)}</td><td>{number(avg)}</td><td>{number(longer)}</td></tr>')
    out.extend(dots)
    out.append('</svg><p class="muted">Each average uses at least two recorded days in the window. Missing days stay blank.</p><details><summary>Daily values · kg</summary><table><tr><th>Date</th><th>Weight</th><th>7-day avg.</th><th>28-day avg.</th></tr>'
               + ''.join(reversed(table)) + '</table></details></div>')
    return ''.join(out)
