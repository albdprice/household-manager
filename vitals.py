"""Offline Apple Health and Garmin imports. Parse only listed metrics and workout durations."""
import csv, io, re, zipfile, math, json
from datetime import date,datetime,timedelta,time
from zoneinfo import ZoneInfo
import preferences as pref
from collections import defaultdict
from statistics import mean
from pathlib import Path
from xml.etree import ElementTree as ET
from organizer import check

TZ=ZoneInfo(pref.TIMEZONE)
DAILY=('steps','sleep_hours','rhr','hrv_ms')
def clock(s):
    return datetime.strptime(s,'%Y-%m-%d %H:%M:%S %z').astimezone(TZ)
def number(v,whole=False):
    n=float(str(v).replace(',','').strip())
    check(math.isfinite(n) and 0<=n<1e8 and (not whole or n.is_integer()),'Invalid health value.')
    return int(n) if whole else round(n,3)
def elapsed(v):
    if ':' not in str(v):return number(v)
    parts=list(map(float,v.split(':')))
    if len(parts)==2:parts.insert(0,0)
    check(len(parts)==3 and all(0<=x<60 for x in parts[1:]),'Use hh:mm:ss.')
    return number(parts[0]*60+parts[1]+parts[2]/60)
def csv_input(stream,first,last):
    data=defaultdict(dict); sessions=[]
    reader=csv.DictReader(io.TextIOWrapper(stream,encoding='utf-8-sig',newline=''))
    check(reader.fieldnames and 'Date' in reader.fieldnames,'Expected a Date column.')
    fields={'Steps':'steps','Sleep hours':'sleep_hours','Sleep Hours':'sleep_hours',
            'Resting Heart Rate':'rhr','Resting HR':'rhr','HRV (ms)':'hrv_ms','HRV ms':'hrv_ms'}
    for r in reader:
        d=date.fromisoformat(r['Date'][:10])
        if not first<=d<=last:continue
        activity=(r.get('Activity Type') or r.get('Activity') or '').strip()
        for k,f in fields.items():
            if not activity and r.get(k) not in (None,'','--'):
                v=number(r[k],f=='steps')
                check(data[d].get(f,v)==v,'Conflicting daily totals for '+str(d))
                data[d][f]=v
        name=activity
        if name:
            mins=elapsed(r.get('Time') or r.get('Minutes') or '')
            check(mins>0,'A workout needs a duration.')
            sessions.append((d,name[:65],mins))
    return data,sessions

def union(spans):
    end=None;minutes=0
    for a,b in sorted(spans):
        start=max(a,end) if end else a
        minutes+=max(0,b-start)
        end=max(b,end or b)
    return minutes/3600

def xml_input(stream,first,last,source):
    steps=defaultdict(set);sleep=defaultdict(set);stats=defaultdict(set)
    workouts=set(); sources=defaultdict(set)
    kinds={'HKQuantityTypeIdentifierStepCount':'steps','HKCategoryTypeIdentifierSleepAnalysis':'sleep_hours',
        'HKQuantityTypeIdentifierHeartRateVariabilitySDNN':'hrv_ms','HKQuantityTypeIdentifierRestingHeartRate':'rhr'}
    events=ET.iterparse(stream,events=('start','end'))
    _,root=next(events)
    for action,node in events:
        if action!='end':continue
        a=node.attrib
        tag=node.tag
        typ=kinds.get(a.get('type')) if tag=='Record' else 'training' if tag=='Workout' else None
        if typ and a.get('endDate','')[:10]>=str(first-timedelta(days=1)):
            src=a.get('sourceName','').strip()
            if (not source or source.casefold()==src.casefold()) and a.get('sourceName')!='Health Manual Entry':
                start=clock(a['startDate']); end=clock(a['endDate'])
                day=end.date() if typ=='sleep_hours' else start.date()
                margin=timedelta(days=int(typ=='sleep_hours'))
                if first-margin<=day<=last+margin:
                    x,y=start.timestamp(),end.timestamp()
                    check(y>=x,'Invalid time range in export.')
                    v=a.get('value','')
                    if typ=='steps' and a.get('unit')=='count':
                        steps[day,src].add((x,y,number(v,True)))
                    elif typ=='sleep_hours' and v.startswith('HKCategoryValueSleepAnalysisAsleep'):
                        # Attribute a contiguous overnight episode to its waking day below.
                        sleep[src].add((x,y))
                    elif typ in ('rhr','hrv_ms') and a.get('unit') in (('ms',) if typ=='hrv_ms' else ('count/min','bpm')):
                        stats[day,typ,src].add((x,number(v)))
                    elif typ=='training' and a.get('duration') and a.get('durationUnit') in ('min','s','hr'):
                        mins=number(a['duration'])*{'min':1,'s':1/60,'hr':60}[a['durationUnit']]
                        if mins>0:
                            name=a['workoutActivityType'].removeprefix('HKWorkoutActivityType')
                            workouts.add((day,name,x,round(mins,2),src))
        node.clear()
        if len(root)>500:root.clear()
    data=defaultdict(dict)
    def choose(day,k,src,v):
        sources[day,k].add(src)
        check(len(sources[day,k])<=1,'Several sources for '+k+' on '+str(day)+'. Choose one exact source from '+', '.join(sorted(sources[day,k])))
        data[day][k]=v
    for (day,src),samples in steps.items():
        end=0
        for a,b,v in sorted(samples):
            check(a>=end,'Overlapping steps on '+str(day)+'. Use the daily CSV instead.')
            end=b
        choose(day,'steps',src,sum(s[2] for s in samples))
    for src,spans in sleep.items():
        groups=[]
        for a,b in sorted(spans):
            if not groups or a>groups[-1][0]+7200:groups.append([b,[]])
            groups[-1][0]=max(b,groups[-1][0]);groups[-1][1].append((a,b))
        nights=defaultdict(list)
        for end,samples in groups:nights[datetime.fromtimestamp(end,TZ).date()].extend(samples)
        for day,samples in nights.items():
            if first<=day<=last:choose(day,'sleep_hours',src,round(union(samples),2))
    for (day,k,src),samples in stats.items():
        choose(day,k,src,round(mean(s[1] for s in samples),2))
    sessions=[]
    for day,name,start,mins,src in sorted(workouts):
        sources[day,'workout'].add(src)
        check(len(sources[day,'workout'])==1,'Choose a single workout source from '+', '.join(sorted(sources[day,'workout'])))
        sessions.append((day,name,mins))
    return data,sessions

def read(path,first,last,source=''):
    path=Path(path)
    check(last<=datetime.now(TZ).date() and first<=last and (last-first).days<=365,'Select up to 366 days ending today or earlier.')
    if path.suffix.lower()=='.zip':
        with zipfile.ZipFile(path) as z:
            names=[i for i in z.infolist() if i.filename.split('/')[-1]=='export.xml']
            check(len(names)==1 and names[0].file_size<=8*1024**3,'Expected one Apple Health export.xml in the ZIP.')
            with z.open(names[0]) as f:return xml_input(f,first,last,source)
    with path.open('rb') as f:
        if path.suffix.lower()=='.csv':return csv_input(f,first,last)
        check(path.suffix.lower()=='.xml','Use a Health ZIP, XML or Garmin CSV.')
        return xml_input(f,first,last,source)

def changes(db,data,sessions):
    changes=[];warnings=[]
    for day,metrics in sorted(data.items()):
        old=db.execute('select * from daily where date=?',(str(day),)).fetchone()
        values={}
        for k,v in metrics.items():
            if old and old[k] is not None:
                if old[k]!=v:warnings.append(str(day)+' · '+k+' already logged, kept existing')
            else:values[k]=str(v)
        if values:
            p={k:str(v) for k,v in dict(old or {}).items() if k!='id' and v is not None}
            p.update(page='daily',date=str(day),record=str(old['id']) if old else '',**values)
            changes.append((str(day)+' · '+', '.join(k+' '+v for k,v in values.items()),p))
    seen=set()
    for d,name,mins in sessions:
        key=(str(d),re.sub('[^a-z]','',name.lower())[:3])
        matches=db.execute("select activity,minutes from training where date=? and coalesce(entry_type,'Completed')='Completed'",(str(d),)).fetchall()
        if key in seen or any(key[1] in re.sub('[^a-z]','',r[0].lower()) or abs((r[1] or 0)-mins)<1 for r in matches):
            warnings.append(str(d)+' · possible repeat '+name+' skipped')
            continue
        seen.add(key)
        changes.append((str(d)+' · '+name+' '+str(mins)+' min',dict(page='training',date=str(d),activity=name,
            entry_type='Completed',minutes=str(mins),notes='Imported workout duration')))
    return changes,warnings
