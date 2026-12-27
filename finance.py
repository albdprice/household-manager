"""Local finance ledger and dependency-free Excel snapshot exporter."""
from collections import Counter
from decimal import Decimal
from datetime import date, timedelta
from io import BytesIO
import re
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED


import preferences as pref
PAY_DATES = pref.PAY_DATES

def init(db):
    db.execute('CREATE TABLE IF NOT EXISTS imports(batch TEXT PRIMARY KEY)')
    db.execute('CREATE TABLE IF NOT EXISTS bank_history(id TEXT PRIMARY KEY,date TEXT,account TEXT,name TEXT,category TEXT,cents INTEGER,expense INTEGER)')
    db.execute('CREATE TABLE IF NOT EXISTS recurring(id INTEGER PRIMARY KEY,name TEXT,cents INTEGER,timing TEXT,status TEXT,source TEXT)')
    for table, columns in {
        'balances': 'id INTEGER PRIMARY KEY,date TEXT UNIQUE NOT NULL,cents INTEGER NOT NULL',
        'transactions': 'id TEXT PRIMARY KEY NOT NULL,date TEXT NOT NULL,category TEXT NOT NULL,description TEXT,cents INTEGER NOT NULL,account TEXT',
        'budgets': 'id INTEGER PRIMARY KEY,month TEXT NOT NULL,category TEXT NOT NULL,cents INTEGER NOT NULL CHECK(cents>=0),UNIQUE(month,category)',
        'bills': 'id INTEGER PRIMARY KEY,name TEXT NOT NULL,due TEXT NOT NULL,cents INTEGER NOT NULL CHECK(cents>=0),frequency TEXT',
        'rewards': 'id INTEGER PRIMARY KEY,date TEXT NOT NULL,program TEXT NOT NULL,points INTEGER NOT NULL,cents INTEGER NOT NULL DEFAULT 0 CHECK(cents>=0),transaction_id TEXT',
    }.items():
        db.execute(f'CREATE TABLE IF NOT EXISTS {table} ({columns})')
    if 'subcategory' not in {r[1] for r in db.execute('PRAGMA table_info(transactions)')}:
        db.execute('ALTER TABLE transactions ADD COLUMN subcategory TEXT')

def summary(db):
    import spending
    today = date.today()
    month = today.isoformat()[:7]
    planned = Counter(dict(db.execute('SELECT category,cents FROM budgets WHERE month=?', (month,))))
    spent = Counter({c:n for c,n in db.execute('SELECT category,SUM(cents) FROM transactions WHERE substr(date,1,7)=? AND date<=? GROUP BY category', (month,str(today))) if c.strip().casefold() not in spending.EXCLUDED})
    budget, actual = sum(planned.values()), sum(spent.values())
    bills = db.execute('SELECT * FROM bills WHERE due<=? ORDER BY due,name', ((today + timedelta(days=30)).isoformat(),))
    return dict(month=month, spent_cents=actual, budget_cents=budget,
                remaining_cents=budget-actual, points=dict(db.execute('SELECT program,SUM(points) FROM rewards GROUP BY program')),
                upcoming=[dict(b) for b in bills],
                categories=[dict(category=k,logged=k in spent,spent_cents=spent[k],budget_cents=planned[k])
                            for k in sorted(set(planned) | set(spent))])


_MAIN = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_PACKAGE = 'http://schemas.openxmlformats.org/package/2006/relationships'
_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.'
_STYLES = f"""<styleSheet xmlns="{_MAIN}">
<numFmts count="1"><numFmt numFmtId="164" formatCode="&quot;$&quot;#,##0.00;[Red](&quot;$&quot;#,##0.00);&quot;–&quot;"/></numFmts>
<fonts count="2"><font><sz val="11"/><color rgb="FF183737"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts>
<fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF154740"/><bgColor indexed="64"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFE4F3EE"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="5"><xf xfId="0"/><xf xfId="0" fontId="1" fillId="2" applyFont="1" applyFill="1"/><xf xfId="0" numFmtId="164" applyNumberFormat="1"/><xf xfId="0" fillId="3" applyFill="1"/><xf xfId="0" fillId="3" numFmtId="164" applyFill="1" applyNumberFormat="1"/></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>"""


def _safe(value):
    return escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', '', str(value))[:32767])


def _sheet(headers, rows, widths, money, totals=False):
    rows=list(rows)
    cols = ''.join(f'<col min="{n}" max="{n}" width="{w}" customWidth="1"/>' for n,w in enumerate(widths,1))
    parts = [f'<worksheet xmlns="{_MAIN}"><sheetViews><sheetView workbookViewId="0" showGridLines="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>{cols}</cols><sheetData>']
    for n, row in enumerate([headers] + rows, 1):
        parts.append(f'<row r="{n}" ht="{27 if n==1 else 20}" customHeight="1">')
        for j, value in enumerate(row):
            col = chr(65+j)
            style = 1 if n==1 else ((2 if n%2 else 4) if col in money else (0 if n%2 else 3))
            cell = f'<c r="{col}{n}" s="{style}"'
            formula = ''
            if isinstance(value,tuple):
                expr, value = value
                formula = f'<f>{_safe(expr)}</f>'
                if value is None:
                    parts.append(f'{cell} t="str">{formula}<v>—</v></c>')
                    continue
            if isinstance(value,int):
                amount = f'{value/100:.2f}' if col in money else str(value)
                parts.append(f'{cell}>{formula}<v>{amount}</v></c>')
            else:
                parts.append(f'{cell} t="inlineStr"><is><t xml:space="preserve">{_safe(value or "")}</t></is></c>')
        parts.append('</row>')
    end = len(rows)+1-int(totals)
    parts.append('</sheetData>')
    if end>1 and not totals:
        parts.append(f'<autoFilter ref="A1:{chr(64+len(headers))}{end}"/>')
    return ''.join(parts) + '</worksheet>'


def export(db, year):
    """Export selected year; bills show the current outstanding schedule across years."""
    year = str(year)
    if not re.fullmatch('[1-9][0-9]{3}', year):
        raise ValueError('Use a four-digit year')
    def entries(table, columns, field='date'):
        return [tuple(r) for r in db.execute(f'SELECT {columns} FROM {table} WHERE substr({field},1,4)=? ORDER BY {field},id', (year,))]
    from spending import subcategory
    import spending
    tx = [(*r[:6],subcategory(r[1],r[2],r[4],r[6])) for r in entries('transactions','date,category,description,cents,account,id,subcategory') if r[1].strip().casefold() not in spending.EXCLUDED]
    plan = entries('budgets','month,category,cents','month')
    points = entries('rewards','date,program,points,cents,transaction_id')
    bills = [tuple(r) for r in db.execute('SELECT due,name,cents,frequency FROM bills ORDER BY due,name')]
    monthly = []
    for i in range(1,13):
        m = f'{year}-{i:02}'
        n = i+1
        budget = sum(r[2] for r in plan if r[0]==m)
        spent = sum(r[3] for r in tx if r[0][:7]==m)
        redeemed = sum(r[3] for r in points if r[0][:7]==m)
        monthly.append([m,(f'SUMIF(Budget!A:A,A{n},Budget!C:C)',budget),
                         (f'SUMIF(Transactions!A:A,A{n}&"-*",Transactions!D:D)',spent),
                         (f'B{n}-C{n}',budget-spent),
                         (f'SUMIF(Rewards!A:A,A{n}&"-*",Rewards!D:D)',redeemed)])
    monthly.append(['Annual total'] + [(f'SUM({c}2:{c}13)',sum(r[j][1] for r in monthly)) for j,c in enumerate('BCDE',1)])
    sheets = {
        'Monthly': _sheet(['Month','Budget CAD','Net spend CAD','Remaining CAD','Redeemed CAD¹'], monthly,[19,20,21,21,23],'BCDE',True),
        'Transactions': _sheet(['Date','Category','Description','Net paid CAD','Account alias','Transaction ID','Subcategory'],tx,[17,25,45,20,24,36,32],'D'),
        'Budget': _sheet(['Month','Category','Budget CAD'],plan,[17,29,21],'C'),
        'Bills': _sheet(['Next due','Bill','Amount CAD','Frequency'],bills,[17,40,21,21],'C'),
        'Rewards': _sheet(['Date','Program','Points change','Redeemed CAD','Transaction ID'],points,[17,30,20,23,36],'D'),
        'Guide': _sheet(['Household',year+' finance snapshot'],[
          ['Coverage','Selected recurring activity only. Missing history or budget does not imply zero spending.'],
          ['Recurring','Reference only. Timing inferred from charges is approximate. Do not add to Spending.'],
          ['Bank history','Selected sources. Expense rows overlap Transactions. Do not sum the two tabs.'],
          ['Cash plan','Estimates only. Review costs outside your plan and re-export after editing.'],
          ['Monthly','Net spend includes signed adjustments. A negative remaining amount means spending exceeds the budget.'],
          ['Transactions','Use the amount already paid after discounts. Positive amounts increase spending. Credits reduce it.'],
          ['Budget','Each category has a monthly limit. Missing limits count as zero.'],
          ['Bills','The current schedule includes all years. A due bill has no effect on spending until logged.'],
          ['Rewards','¹ Redemption value is shown separately and never subtracted again. Points are changes during this year.'],
          ['Updates','Use Edit ledger and Edit limits. Save as .xlsx and preview one month in Money sheet. Other tabs are snapshots.'],
          ['Amounts','Positive CAD on edit tabs. Use Expense, Refund or Income. Income records a cleared deposit. Keep dates as YYYY-MM-DD text.'],
          ['Rows','Keep Key and Version unchanged. Add rows with both blank. Linked rows require their source. Removing a row never deletes it.'],
          ['In and out','Partial records. Excludes transfers and card payments. Net spending excludes debt. In less out includes debt and other outflows.'],
          ['Budget less spend','Limits less net spending. A dash means no limit recorded. Negative values are over budget.'],
          ['Review','Check overlaps before relying on the totals. Re-export after each import to get new versions.']], [20,120],'')
    }
    sheets['Recurring']=_sheet(['Name','CAD per occurrence','Timing','Status','Evidence and assumptions'],db.execute('SELECT name,cents,timing,status,source FROM recurring ORDER BY name'),[32,23,32,22,85],'B')
    sheets['Bank history']=_sheet(['Date','Account','Description','Category','CAD out (+) / in (-)','In spending at import'],db.execute("SELECT date,account,name,category,cents,CASE expense WHEN 1 THEN 'Yes' ELSE 'No' END FROM bank_history WHERE substr(date,1,4)=? ORDER BY date DESC",(year,)),[17,22,31,25,26,25],'E')
    if year==pref.PLAN_START[:4] and pref.has_plan(db):
        start,projection=cash_projection(db)
        sheets['Cash plan']=_sheet(['Month','Est. net pay','Budget','Debt and phone','Investments','Last rent','Net change','Opening estimate','Projected close'],projection,[16,19,19,22,18,18,20,22,22],'BCDEFGHI')
        sheets['Chequing']=_sheet(['As of','Primary estimate CAD','Use'],[(d,n,'Opening estimate for plan' if start==(d,n) else 'Observation') for d,n in td_balances(db)],[20,20,38],'B')
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='debts'").fetchone():
        sheets['Debt balances']=_sheet(['Date','Account','Balance CAD','Source'],db.execute("SELECT date,account,cast(cents AS INTEGER),notes FROM debts WHERE substr(date,1,4)=? ORDER BY date DESC,account",(year,)),[18,30,20,70],'C')
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='accounts'").fetchone():
        sheets['Accounts']=_sheet(['Account','Date','Kind','CAD','Floor CAD','Basis'],entries('accounts','account,date,kind,cents,floor_cents,basis'),[30,18,20,17,17,19],'DE')
        sheets['Movements']=_sheet(['Item','Date','From','Kind','To','CAD','Status','Category','Spending ID'],entries('flows','name,date,account,kind,destination,cents,status,category,transaction_id'),[25,18,22,18,22,16,18,20,30],'F')
        sheets['Reimbursements']=_sheet(['Claim','CAD','Stage','Follow up','Deposit','Account'],db.execute('SELECT name,cents,stage,follow_up,deposited,account FROM claims'),[32,20,18,20,20,20],'B')
        sheets['Reserves']=_sheet(['Goal','Kind','Due','Target CAD','Saved CAD'],db.execute('SELECT name,kind,due,cents,saved_cents FROM funds'),[30,22,18,20,20],'DE')
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='evidence'").fetchone():
        import ledger
        activity,limits,ambiguous=ledger.rows(db,year+'-')
        dated=[]
        for m in range(1,13):
            key=f'{year}-{m:02}'
            records=[r for r in activity if r[0].startswith(key)]
            totals=ledger.totals(records)
            fields=['Income','Reimbursement','Expense','Refund','Debt','Outflow']
            i=m+1
            f=[]
            # Accept both ISO text and Excel dates when a new entry is typed.
            dates="'Edit ledger'!$A$2:$A$10000"
            amounts="'Edit ledger'!$G$2:$G$10000"
            types="'Edit ledger'!$B$2:$B$10000"
            begin=f'DATE(LEFT($A{i},4),RIGHT($A{i},2),1)'
            end=f'DATE(LEFT($A{i},4),RIGHT($A{i},2)+1,1)'
            for j,label in enumerate(fields):
                col=chr(66+j)
                expr=(f'SUMIFS({amounts},{dates},$A{i}&"-*",{types},{col}$1)'
                      f'+SUMIFS({amounts},{dates},">="&{begin},{dates},"<"&{end},{types},{col}$1)')
                f.append((expr,totals[label]))
            monthlimits=[int(Decimal(r[2])*100) for r in limits if r[0]==key]
            allowed=sum(monthlimits) if monthlimits else None
            months="'Edit limits'!$A$2:$A$10000"
            caps="'Edit limits'!$C$2:$C$10000"
            counts=f'COUNTIF({months},$A{i})+COUNTIF({months},{begin})'
            lim=f'IF({counts}=0,"—",SUMIF({months},$A{i},{caps})+SUMIF({months},{begin},{caps}))'
            room=f'IF(ISNUMBER(J{i}),J{i}-H{i},"—")'
            dated.append([key,*f,(f'D{i}-E{i}',totals['Spending']),(f'B{i}+C{i}-H{i}-F{i}-G{i}',totals['Difference']),
                (lim,allowed),(room,None if allowed is None else allowed-totals['Spending']),'Partial' if records else 'No activity logged'])
        front={'In and out':_sheet(['Month',*fields,'Net spending','In less out','Budget','Budget less spend','Export coverage'],dated,[15,16,21,16,16,16,16,18,18,17,23,23],'BCDEFGHIJK'),
            'Edit ledger':_sheet(ledger.HEAD,[r[:-3]+[int(Decimal(r[-3])*100),*r[-2:]] for r in activity],[16,20,44,26,24,22,17,36,27],'G'),
            'Edit limits':_sheet(ledger.LIMIT,[r[:-3]+[int(Decimal(r[-3])*100),*r[-2:]] for r in limits],[16,32,17,16,27],'C')}
        if ambiguous:front['Check overlaps']=_sheet(['Date','Excluded possible repeat','CAD'],ambiguous,[18,46,22],'')
        matched=list(ledger.matched_export(db,year))
        if matched:
            front['Refund matches']=_sheet(['Purchase','Account','Category','Charge date','Paid CAD','Credit dates','Credited CAD','Net cost CAD','Date and source notes'],matched,[37,20,17,18,16,25,17,16,82],'EGH')
        sheets={**front,**sheets}
    out = BytesIO()
    with ZipFile(out,'w',ZIP_DEFLATED) as z:
        def relationships(items):
            return f'<Relationships xmlns="{_PACKAGE}">' + ''.join(f'<Relationship Id="rId{i}" Type="{_REL}/{kind}" Target="{path}"/>' for i,(kind,path) in enumerate(items,1)) + '</Relationships>'
        z.writestr('_rels/.rels',relationships([('officeDocument','xl/workbook.xml')]))
        links, names = [], []
        types = {'xl/workbook.xml':'sheet.main','xl/styles.xml':'styles'}
        z.writestr('xl/styles.xml',_STYLES)
        for i,(name,xml) in enumerate(sheets.items(),1):
            path = f'worksheets/sheet{i}.xml'
            z.writestr('xl/'+path,xml)
            types['xl/'+path] = 'worksheet'
            links.append(('worksheet',path))
            names.append(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>')
        z.writestr('xl/_rels/workbook.xml.rels',relationships(links+[('styles','styles.xml')]))
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><sheets>' + ''.join(names) + '</sheets><calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>')
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>' + ''.join(f'<Override PartName="/{p}" ContentType="{_MIME}{kind}+xml"/>' for p,kind in types.items()) + '</Types>')
    return out.getvalue()

def forecast(db):
    rows=[]
    for period,(income,debt,transfer,deposit) in sorted(pref.PERIODS.items()):
        plan=db.execute('SELECT SUM(cents) FROM budgets WHERE month=?',(period,)).fetchone()[0]
        if plan is not None:
            rows.append([period,income,plan,debt,transfer,deposit,income-plan-debt-transfer-deposit])
    return rows

def td_balances(db):
    balances=dict(db.execute('SELECT date,cents FROM balances'))
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='accounts'").fetchone():
        balances.update(db.execute("SELECT date,cents FROM accounts WHERE account=? AND basis='Confirmed'",(pref.PRIMARY,)))
    return sorted(balances.items(),reverse=True)

def cash_projection(db):
    """Use the latest pre-plan observation or a confirmed prior month-end balance."""
    balances = td_balances(db)
    start = next(((d,n) for d,n in balances if d<pref.PLAN_START), None)
    running = start[1] if start else None
    observed = dict(balances)
    result = []
    expected = pref.PLAN_START[:7]
    for row in forecast(db):
        month = row[0]
        previous = (date.fromisoformat(month+'-01')-timedelta(days=1)).isoformat()
        if month != expected:
            running = None
        expected = str(date.fromisoformat(month+'-01')+timedelta(days=32))[:7]
        running = observed.get(previous, running)
        end = None if running is None else running+row[-1]
        result.append(row+[running,end])
        running = end
    return start,result


def register_view(db,key):
    return pref.RULES.register_view(db,key) if pref.RULES else ''

def monthly_data(db):
    import spending
    """Keep unplanned categories distinct from zero limits and unlogged months."""
    months = {}
    def category(month, name):
        return months.setdefault(month, {}).setdefault(name, {})
    for m, name, amount in db.execute('SELECT month,category,cents FROM budgets'):
        category(m, name)['limit'] = amount
    for m, name, amount in db.execute(
            'SELECT substr(date,1,7),category,SUM(cents) FROM transactions GROUP BY 1,2'):
        if name.strip().casefold() not in spending.EXCLUDED:category(m, name)['spent'] = amount
    cash, closing = {}, {}
    start = None
    if pref.has_plan(db):
        start,projection=cash_projection(db)
        for row in projection:
            cash[row[0]]=row[6]
            closing[row[0]]=row[8]
    pending = db.execute("SELECT cents FROM recurring WHERE name=? AND status='Pending'",(pref.CLAIM,)).fetchone()
    return dict(months=months, cash=cash, closing=closing, start=start,
                pending=pending[0] if pending else None)
