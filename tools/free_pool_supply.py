"""Bounded metadata-only free-pool replenishment. Appends; never simulates or submits."""
import fcntl,json,sqlite3,time,hashlib
from datetime import datetime,timezone,timedelta
from pathlib import Path

def read(p):
 try:return json.loads(p.read_text())
 except FileNotFoundError:return {}
def save(p,d):
 p.parent.mkdir(parents=True,exist_ok=True);t=p.with_suffix('.pending');t.write_text(json.dumps(d,ensure_ascii=False,allow_nan=False));t.replace(p)
class FreeSupply:
 def __init__(self,root,client,clock=time.time):
  self.root=Path(root);self.client=client;self.clock=clock;self.out=self.root/'30_runs/free_supply';self.out.mkdir(parents=True,exist_ok=True)
 def tick(self,state,settings):
  region=settings.get('region');universe=settings.get('universe');delay=settings.get('delay')
  scoped=region=='HKG' and universe in ('TOP800','TOP500') and delay==1
  prefix=('hkg_'+universe.lower()+'_') if scoped else ''
  now=self.clock();st=self.out/(prefix+'state.json');lock=(self.out/(prefix+'process.lock')).open('a')
  try:
   try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
   except BlockingIOError:return {'status':'BUSY','added':0}
   history=read(st)
   if now<history.get('next_at',0) and history.get('status')!='WAIT_POLICY':return {'status':'BACKOFF','added':0,'next_at':history['next_at']}
   if not scoped and any(settings.get(k)!=v for k,v in [('region','USA'),('universe','TOP3000'),('delay',1),('instrumentType','EQUITY')]):return {'status':'SCOPE','added':0}
   if settings.get('instrumentType')!='EQUITY':return {'status':'SCOPE','added':0}
   path=self.root/f'foundation/free_fields_{region.lower()}_{universe.lower()}_d{delay}.json';pool=read(path)
   day=datetime.fromtimestamp(now,timezone(timedelta(hours=8))).strftime('%Y-%m-%d')
   expired=pool.get('valid_through','')<day  # snapshot expiry invalidates old qualifications, not user authorization to fetch fresh metadata
   ai=state.get('ai') or {};skip=set(ai.get('skip_datasets',{}))|{'model110'};excluded=set(ai.get('exclude_fields',{}))
   black=self.root/'foundation/blacklist.txt'
   if black.exists():excluded|={l.split('#')[0].strip() for l in black.read_text().splitlines()}
   # Catalog is a discovery hint only; each added field needs an exact live zero count.
   db=sqlite3.connect('file:'+str(self.root/'foundation/fields.sqlite')+'?mode=ro',uri=True)
   try:datasets=[r[0] for r in db.execute("SELECT ds FROM fields WHERE region=? AND alphas=0 AND cov>=0.5 AND type IN ('MATRIX','VECTOR') GROUP BY ds ORDER BY count(*) DESC,ds",(region,)) if r[0] not in skip]
   finally:db.close()
   if state.get('allowed_categories'):
    db=sqlite3.connect('file:'+str(self.root/'foundation/fields.sqlite')+'?mode=ro',uri=True)
    try:permitted={r[0] for r in db.execute('SELECT DISTINCT ds,cat FROM fields WHERE region=?',(region,)) if r[1] in state['allowed_categories']}
    finally:db.close()
    datasets=[ds for ds in datasets if ds in permitted]
   scans=history.setdefault('datasets',{});eligible=[d for d in datasets if scans.get(d,{}).get('next_at',0)<=now]
   if not eligible:
    history.update(next_at=now+300,status='WAIT_DATASETS',at=now);save(st,history);return {'status':'WAIT_DATASETS','added':0}
   ds=min(eligible,key=lambda d:scans.get(d,{}).get('at',0));prior=scans.get(ds,{});offset=prior.get('offset',0)
   params=dict(instrumentType='EQUITY',region=region,universe=universe,delay=delay,limit=50,offset=offset);params['dataset.id']=ds;params['alphaCount<']=0
   if state.get('theme_required'):params['theme']='true'
   try:
    response=self.client.get('https://api.worldquantbrain.com/data-fields',params=params,retries=0)
    if response.status_code!=200:
     delay=max(120,float(response.headers.get('Retry-After') or 0)) if response.status_code==429 else 300
     history.update(next_at=now+delay,status='HTTP_'+str(response.status_code),at=now);save(st,history);return {'status':history['status'],'added':0}
    payload=response.json();rows=payload.get('results');total=payload.get('count')
    if not isinstance(rows,list) or not isinstance(total,int):raise ValueError('metadata format')
    if state.get('theme_required'):
     from tools.theme_catalog import record_fields,allows
     record_fields(self.root,settings,rows,now,theme_requested=True)
     rows=[r for r in rows if allows(self.root,settings,[r.get('id')],now)]
   except Exception as exc:
    history.update(next_at=now+300,status='METADATA_ERROR',error_type=type(exc).__name__,at=now);save(st,history);return {'status':'METADATA_ERROR','error_type':type(exc).__name__,'added':0}
   known={r['field'] for r in pool.get('fields',[])}
   done={r.get('field') for r in state.get('closed',{}).values()}|set(state.get('free_opened',[]))
   done|={r.get('field') for r in state.get('families',{}).values()}
   added=[];verified=set()
   for r in rows:
    f=r.get('id');cov=r.get('coverage');count=r.get('alphaCount')
    from tools.dataset_supply import primary_signal_field
    if not primary_signal_field(f):continue
    if not f or f in excluded or isinstance(count,bool) or count!=0:continue
    if (r.get('dataset') or {}).get('id')!=ds or r.get('type') not in ('MATRIX','VECTOR'):continue
    if not isinstance(cov,(int,float)) or not .5<=cov<=1:continue
    verified.add(f)
    if f in known or f in done:continue
    added.append(dict(field=f,dataset=ds,type=r['type'],alphas=0,coverage=cov,category=(r.get('category') or {}).get('id'),users=r.get('userCount'),created=r.get('dateCreated'),source='free_pool',live_verified_at=now));known.add(f)
   if expired:
    pool['zero_fields']=sorted(verified);pool['valid_through']=day;pool['refreshed_from_live_metadata_at']=now
    pool['qualification_scope']='Only zero_fields verified by current-day live metadata; historical fields retained as queue/provenance.'
   if added:
    pool['fields']=pool.get('fields',[])+added;pool['zero_fields']=sorted(set(pool.get('zero_fields',[]))|{r['field'] for r in added});pool['supplemented_at']=now
    save(path,pool)
   elif expired:save(path,pool)
   finished=not rows or offset+50>=total
   scans[ds]={'offset':0 if finished else offset+50,'next_at':now+21600 if finished else now,'at':now}
   evidence={'at':now,'dataset':ds,'offset':offset,'count':total,'returned':len(rows),'added':added,'scope':settings,'free_policy_valid_through':pool['valid_through']}
   digest=hashlib.sha256(json.dumps(evidence,sort_keys=True).encode()).hexdigest()[:20];save(self.out/(str(int(now))+'-'+digest+'.json'),evidence)
   history.update(next_at=now+60,status='APPENDED' if added else 'SCANNED',at=now,last_dataset=ds,last_added=len(added));save(st,history)
   return {'status':history['status'],'added':len(added),'dataset':ds,'next_at':history['next_at']}
  finally:lock.close()
