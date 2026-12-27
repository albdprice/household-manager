"""Household recipe notebook and daily logs."""
from datetime import date,timedelta
from html import escape
import meals, weighins, preferences as pref

NUTRIENTS={'kcal':('Calories','kcal'),'protein_g':('Protein','g'),'carbs_g':('Carbohydrates','g'),
           'fat_g':('Fat','g'),'fibre_g':('Fibre','g'),'sodium_mg':('Sodium','mg'),'sugars_g':('Sugar','g')}
RECOVERY={'weight_kg':('Weight','kg'),'sleep_hours':('Sleep','h'),'rhr':('Resting heart rate','bpm'),'hrv_ms':('HRV','ms')}
METRICS={'steps':('Steps','steps'),'water_ml':('Water','mL'),**NUTRIENTS,**RECOVERY,'training_minutes':('Training','min')}

def series(db,end):
    dates=[(end-timedelta(days=i)).isoformat() for i in reversed(range(57))]
    records={r['date']:r for r in db.execute('SELECT * FROM daily WHERE date BETWEEN ? AND ?', (dates[0],dates[-1]))}
    values={k:[records[d][k] if d in records else None for d in dates] for k in METRICS if k!='training_minutes'}
    training=dict(db.execute("SELECT date,sum(minutes) FROM training WHERE coalesce(entry_type,'Completed')='Completed' AND date BETWEEN ? AND ? GROUP BY date",(dates[0],dates[-1])))
    values['training_minutes']=[training.get(d) for d in dates]
    _,values['weight_kg']=weighins.history(db,end,len(dates))
    values['status']=[status(records.get(d),str(end)) for d in dates]
    targets={'steps':[pref.STEPS]*len(dates),'water_ml':[goal(db,d) for d in dates]}
    return dates,values,targets

def status(row,end):
    if not row or not any(row[k] is not None for k in NUTRIENTS):return 'No data'
    if row['nutrition_status']=='Complete':return 'Complete'
    return 'Incomplete' if row['date']<end or row['nutrition_status']=='Incomplete' else 'In progress'

def eligible(values,k):
    return [n if k not in NUTRIENTS or s=='Complete' else None for n,s in zip(values[k],values['status'])]

def average(values):
    known=[v for v in values if v is not None]
    return sum(known)/len(known) if known else None

def fmt(n):
    return '—' if n is None else f'{n:,.1f}'.removesuffix('.0')

def chart(key,dates,values,targets,days):
    if key=='weight_kg':return weighins.chart(dates,values[key],days)
    title,unit=METRICS[key]
    data=values[key]
    goals=targets.get(key,[None]*len(data))
    known=[n for n in data[-days:] if n is not None]
    if not known:
        return f'<div><b>{title}</b><p class=muted>No {title.lower()} recorded in the last {days} days.</p></div>'
    valid=eligible(values,key)
    trend=[]
    for i in range(len(data)-days,len(data)):
        sample=[v for v in valid[i-6:i+1] if v is not None]
        trend.append(average(sample) if len(sample)>=2 and valid[i] is not None else None)
    scale=max([1]+known+[n or 0 for n in goals[-days:]+trend])
    y=lambda n: 150-125*n/scale
    width=420/days
    out=[f'<div><b>{title}</b> · {len(known)}/{days} days logged',
         f'<div class="muted">Today {fmt(data[-1])} {unit} · Average {fmt(average(valid[-days:]))} {unit}</div>',
         f'<svg role="img" aria-label="{title} over {days} days" viewBox="0 0 490 184">']
    for level in [0,scale/2,scale]:
        h=y(level)
        out.append(f'<path d="M55 {h}h420" stroke="#dae5df"/><text x="51" y="{h+4}" text-anchor="end">{fmt(level)}</text>')
    dots=[]
    table=[]
    for i,(d,n,g,v) in enumerate(zip(dates[-days:],data[-days:],goals[-days:],trend)):
        x=55+(i+.5)*width
        label=date.fromisoformat(d).strftime('%b %d')
        if i in {0,(days-1)//2,days-1}:
            out.append(f'<text x="{max(80,min(460,x))}" y="174" text-anchor="middle">{label}</text>')
        tip=f'{d} · {fmt(n)} {unit}'
        if key in NUTRIENTS:tip+=' · '+values['status'][i-days]
        if n is None:
            out.append(f'<text x="{x}" y="145" text-anchor="middle" fill="#70857d"><title>{d} · Unlogged</title>–</text>')
        else:
            color='#137464' if key=='steps' else '#3077a1' if key=='water_ml' else '#715698'
            if key in NUTRIENTS and valid[i-days] is None:color='#ae8d5c'
            out.append(f'<rect x="{x-width*.34}" y="{min(148,y(n))}" rx="2" width="{width*.68}" height="{max(2,150-y(n))}" fill="{color}"><title>{tip}</title></rect>')
        if g:
            out.append(f'<path d="M{x-width/2} {y(g)}h{width}" stroke="#233d38" stroke-width="2" stroke-dasharray="5 3"><title>Goal {fmt(g)}</title></path>')
        if v is not None:
            if i and trend[i-1] is not None:
                dots.append(f'<path d="M{x-width} {y(trend[i-1])}L{x} {y(v)}" stroke="#d96719" stroke-width="3"/>')
            dots.append(f'<circle cx="{x}" cy="{y(v)}" r="3.5" fill="#d96719" stroke="white"><title>{d} · 7-day average {fmt(v)}</title></circle>')
        table.append(f'<tr><td>{d}</td><td>{fmt(n)}</td><td>{fmt(g or None)}</td><td>{fmt(v)}</td></tr>')
    out.extend(dots)
    out.append(f'</svg><details><summary>Daily values · {unit}</summary><table><tr><th>Date</th><th>Logged</th><th>Goal</th><th>7-day avg.</th></tr>'+''.join(reversed(table))+'</table></details></div>')
    return ''.join(out)

def trends(db,offline):
    dates,values,targets=series(db,date.today())
    dest='#daily' if offline else '/?page=daily'
    out=[f"""<article class="habits" id="weight-trend"><div class="habithead"><h2>Daily trends</h2>
        <a href="{dest}">Daily check-in</a>
        <select aria-label="Days shown" onchange="for(const p of this.closest('.habits').querySelectorAll('[data-period]'))p.hidden=p.dataset.period!==this.value">
        <option value="7">7 days</option><option value="14" selected>14 days</option><option value="30">30 days</option></select></div>
        <p class="muted">Bars show logged totals. Dashes mark missing days. The dashed line shows your goal. Orange shows the trailing 7-day average from at least two logged days. Gold food bars show partial intake. Only complete days enter food averages.</p>"""]
    for days in (7,14,30):
        out.append(f'<div data-period="{days}"'+(' hidden' if days!=14 else '')+'><div class="habitgrid activity-trends">')
        for key in ('weight_kg','steps','water_ml'):
            out.append(chart(key,dates,values,targets,days))
        out.append('</div><h3>Nutrition · actual intake</h3>')
        logged=[k for k in NUTRIENTS if any(n is not None for n in values[k][-days:])]
        if logged:
            out.append('<div class="habitgrid">'+''.join(chart(k,dates,values,targets,days) for k in logged)+'</div>')
        else:
            out.append('<p class="muted">Add daily totals for calories, protein, carbohydrates, fat, fibre or sodium to see charts. Planned meals stay separate.</p>')
        out.append('</div>')
    return ''.join(out)+'</article>'

SCHEMAS={
'recipes':dict(recipe='text',portions='number',ingredients='text',method='text',next_time='text'),
'feedback':dict(recipe='text',date='date',worked='text',change='text'),
'daily':dict(date='date',steps='number',water_ml='number',target_ml='number',nutrition_status='text',**dict.fromkeys(NUTRIENTS,'number'),**dict.fromkeys(RECOVERY,'number'),notes='text')}
HINTS={'recipes':'Save ideas or edit a recipe. Ingredients are for the listed batch. Changes here do not change the Week 1 forecast or deduct stock. Use Feedback after cooking.',
'feedback':'Use the same recipe title each time to keep a searchable cooking history. Record what worked and what to change.',
'daily':'Water buttons save immediately for the displayed date. For a correction type the full total and use Save entry. Leave unsupplied values blank. Mark nutrition Complete only after the final diary total. Earlier partial days show as Incomplete. Nutrition is optional. Use actual intake from your diary or confirmed portions. Enter daily totals and edit to update. Blank means unknown. Your water goal carries forward until changed. Enter zero as the target to disable it.'}

def init(db):
    db.execute('CREATE TABLE IF NOT EXISTS water_taps(tap_id TEXT PRIMARY KEY,date TEXT NOT NULL,ml INTEGER NOT NULL)')
    existing={r[1] for r in db.execute('PRAGMA table_info(daily)')}
    if 'nutrition_status' not in existing:db.execute("ALTER TABLE daily ADD COLUMN nutrition_status TEXT DEFAULT 'In progress'")
    for field in [*NUTRIENTS,*RECOVERY]:
        if field not in existing:
            db.execute(f'ALTER TABLE daily ADD COLUMN {field} REAL')
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS daily_date ON daily(date)')
    if db.execute('PRAGMA user_version').fetchone()[0]==0:
        foods=meals._read('nutrition.json')['foods']
        for meal,title,keys,split,method in meals.RECIPES:
            parts=[]
            for key in keys.split():
                f=foods[key]
                n=f['weekly_use']*split.get(key,1)
                if n: parts.append(f"{n:g} {f['unit']} {f['name']}")
            db.execute('INSERT INTO recipes(recipe,portions,ingredients,method,next_time) VALUES(?,?,?,?,?)',
                       (title,7,'\n'.join(parts),'\n'.join(method),'Week 1 starting recipe · '+meal))
        db.execute('PRAGMA user_version=1')

def goal(db,day):
    row=db.execute('SELECT target_ml FROM daily WHERE date<=? AND target_ml IS NOT NULL ORDER BY date DESC LIMIT 1',(day,)).fetchone()
    return row[0] if row else (pref.WATER if day >= pref.CONFIG.get('water_since','') else None)

def recap(db):
    def status(value,target,unit):
        if value is None:return 'Unlogged'
        if not target:return f'{value:,.0f} {unit} · no goal'
        return f'{value:,.0f} / {target:,.0f} {unit} · '+('met' if value>=target else f'{target-value:,.0f} short')
    items=[]
    _,weights=weighins.history(db,date.today(),2)
    for offset in (0,1):
        d=(date.today()-timedelta(days=offset)).isoformat()
        row=db.execute('SELECT steps,water_ml FROM daily WHERE date=?',(d,)).fetchone()
        steps,water=row or (None,None)
        items.append(f"<tr><th>{d}</th><td>{status(steps,pref.STEPS,'steps')}</td><td>{status(water,goal(db,d),'mL')}</td><td>{weighins.number(weights[-offset-1])}</td></tr>")
    return '<article class=day-recap><h3>Daily check-in</h3><table><tr><th>Date</th><th>Walking</th><th>Water</th><th>Weight (kg)</th></tr>'+''.join(items)+'</table><p>Manual totals · Set the water goal in Daily check-in. Blank days are unknown.</p></article>'

def extra(db,k):
    if k in ('home','daily'):return recap(db)
    if k=='recipes':
        cards=[]
        for r in db.execute('SELECT * FROM recipes ORDER BY id DESC'):
            notes=db.execute('SELECT * FROM feedback WHERE lower(trim(recipe))=lower(trim(?)) ORDER BY date DESC,id DESC LIMIT 3',(r['recipe'],))
            parts=[escape(str(r[key] or '')) for key in ('recipe','ingredients','method','next_time')]
            comments=''.join('<p>'+escape(' · '.join(filter(None,[n['date'],n['worked'],n['change']])))+'</p>' for n in notes)
            cards.append(f'<article><details><summary>{parts[0]} · {r["portions"]:g} portions</summary><div style="white-space:pre-wrap"><h3>Ingredients</h3>{parts[1]}<h3>Method</h3>{parts[2]}<p>{parts[3]}</p></div>{comments}</details></article>')
        return ''.join(cards)
    if k=='feedback':
        return '<datalist id=recipeNames>'+''.join('<option value="'+escape(r[0])+'">' for r in db.execute('SELECT recipe FROM recipes'))+'</datalist>'
    return ''


def insights(db):
    dates,v,t=series(db,date.today())
    rows=[]
    for k,(name,unit) in METRICS.items():
        valid=eligible(v,k)
        show=weighins.number if k=='weight_kg' else fmt
        def mean(n):
            count=sum(x is not None for x in valid[-n:])
            value=average(valid[-n:]) if k!='weight_kg' or count>=2 else None
            return show(value)+f' · {count}/{n}'
        rows.append(f'<tr><th>{name} ({unit})</th><td>{show(v[k][-1])}</td><td>{mean(7)}</td><td>{mean(28)}</td></tr>')
    out='<article><h2>'+v['status'][-1]+' · food diary</h2><p>Today shows actual entries so far. Food averages include only days marked Complete. Other averages include recorded days only. Training minutes sum completed sessions by day.</p><table><tr><th>Metric</th><th>Today</th><th>7 days · coverage</th><th>28 days · coverage</th></tr>'+''.join(rows)+'</table></article>'
    out+='<article><h3>Last 28 days</h3><div class=habitgrid>'+''.join(chart(k,dates,v,t,28) for k in METRICS)+'</div></article>'
    long_dates,weights=weighins.history(db,date.today(),117)
    out+='<details class="panel"><summary>Weight · last 90 days</summary><p>'+weighins.summary(weights)+'</p><div class="habitgrid">'+weighins.chart(long_dates,weights,90)+'</div></details>'
    return out+'<details><summary>Food diary coverage</summary>'+''.join(f'<p>{d} · {s}</p>' for d,s in reversed(list(zip(dates[-28:],v['status'][-28:]))))+'</details>'

WATER_INCREMENTS=(250,500,750)

def add_water(db,p):
    """Add only the confirmed increment, even if the open form is stale."""
    day=date.fromisoformat(p['date'])
    if day>date.today() or (p.get('today_only')=='1' and day!=date.today()):
        raise ValueError('Date changed. Reopen the correct day before adding water.')
    amount=int(p['ml'])
    token=p['tap_id']
    if amount not in WATER_INCREMENTS or len(token)!=32 or any(c not in '0123456789abcdef' for c in token):
        raise ValueError('Use a water button.')
    existing=db.execute('SELECT date,ml FROM water_taps WHERE tap_id=?',(token,)).fetchone()
    if existing:
        if tuple(existing)!=(day.isoformat(),amount):raise ValueError('Conflicting water request.')
        return
    db.execute('INSERT INTO water_taps(tap_id,date,ml) VALUES(?,?,?)',(token,day.isoformat(),amount))
    db.execute("""INSERT INTO daily(date,water_ml,nutrition_status) VALUES(?,?,'No data')
        ON CONFLICT(date) DO UPDATE SET water_ml=coalesce(daily.water_ml,0)+excluded.water_ml""",(day.isoformat(),amount))

def water_buttons(day,amount):
    baseline='' if amount is None else str(int(amount))
    buttons=''.join(f'<button type="button" data-ml="{ml}">+{ml} mL</button>' for ml in WATER_INCREMENTS)
    return f"""<div class="water-save" data-day="{day}" data-today="{int(day==str(date.today()))}">
        <input type=hidden name=water_saved value="{baseline}">
        <div class="quickwater">{buttons}</div>
        <output aria-live="polite">Tap to save water immediately. Use Save entry for typed changes.</output>
        <noscript>Enable JavaScript for quick adds or edit the total and save the entry.</noscript></div>"""
