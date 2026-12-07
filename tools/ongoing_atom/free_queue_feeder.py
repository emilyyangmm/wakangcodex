"""Persistent, bounded free-only research replenishment through existing scheduler."""
import argparse,datetime,fcntl,hashlib,json,pathlib,re,sqlite3,sys,time
import requests
ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
import smart_policy as P
sys.path.insert(0,str(ROOT/'lib'))
from pool_rules import dataset_blacklist
RUN=ROOT/'30_runs/smart_usa_d1_opt'; OUT=ROOT/'tracking/free_queue_continuous';OUT.mkdir(exist_ok=True)
def read(p,default=None):
 try:return json.loads(p.read_text())
 except (FileNotFoundError,json.JSONDecodeError):return default

def candidates():
 zero=set(read(ROOT/'foundation/free_fields_usa_top3000_d1.json',{}) .get('zero_fields',[]))
 state=read(RUN/'state.json',{});ai=state.get('ai',{})
 blocked=set(ai.get('skip_datasets',{})) | dataset_blacklist(ROOT);excluded=set(ai.get('exclude_fields',{}))
 db=sqlite3.connect(ROOT/'foundation/fields.sqlite')
 rows=db.execute("SELECT field,ds,type,cat,cov FROM fields WHERE region='USA' AND alphas=0 AND cov>=0.3").fetchall();db.close()
 m=sqlite3.connect(ROOT/'foundation/field_meta.sqlite');dates=dict(m.execute("SELECT field,created FROM field_meta WHERE region='USA'").fetchall());m.close()
 good=[]
 for f,ds,typ,cat,cov in rows:
  if f not in zero or ds in blocked or ds=='model110' or f in excluded or cat not in {'analyst','fundamental','model','risk','sentiment','news','earnings','insiders','institutional','shortinterest','macro','option','socialmedia','imbalance','institutions'} or typ not in {'MATRIX','VECTOR'}:continue
  if re.search(r'currency|crncy|_iso|_code|_flag|indicator|estimate_count|number_of|_nfields|report_date|report_dt|embedding|similarity|actual_',f):continue
  if RUN.name!='smart_usa_d1_ra' and not re.search(r'cashflow|cash_flow|profit|margin|revision|growth|debt|leverage|coverage|earnings|eps|roe|roa|return_on|sentiment|risk|volatility|relevance|attention|imbalance|short_interest|short_sale',f):continue
  score=cov+(0.25 if cat in {'analyst','fundamental'} else 0)+(0.15 if re.search(r'revision|cashflow|profit|roe|roa',f) else 0)
  good.append({'field':f,'dataset':ds,'type':typ,'category':cat,'coverage':cov,'score':score,'created':dates.get(f,'')})
 # Round-robin data sets prevents thousands of similar analyst periods dominating.
 pools={}
 for x in sorted(good,key=lambda x:-x['score']):pools.setdefault(x['dataset'],[]).append(x)
 result=[]
 while any(pools.values()):
  for v in pools.values():
   if v:result.append(v.pop(0))
 seeds=read(ROOT/'tracking/free_queue_continuous/history_promising.json',[])
 seen_seed=set();prior=[]
 for seed in seeds:
  if seed['sharpe']<1.2 or seed['fitness']<0.8 or len(seed['fields'])!=1:continue
  f=seed['fields'][0]
  if f in excluded or f in seen_seed or re.search(r'_flag|indicator',f):continue
  row=next((x for x in rows if x[0]==f),None)
  if not row or f not in zero or row[1] in blocked:continue
  prior.append({'field':f,'dataset':row[1],'type':row[2],'category':row[3],'coverage':row[4],'created':dates.get(f,''),'seed_expr':seed['expr'],'seed_alpha':seed['alpha']});seen_seed.add(f)
 pool=prior+result
 if RUN.name=='smart_usa_d1_ra':
  unlit=set(read(ROOT/'tracking/usa_unlit_towers_20261130/verified_effective_towers.json',{}).get('unlit',[]))
  pool=[row for row in pool if row.get('category') in unlit]
 return sorted(pool,key=lambda x:(0 if x.get('category') in {'option', 'macro', 'sentiment', 'fundamental', 'socialmedia', 'institutions', 'insiders', 'shortinterest', 'earnings', 'imbalance', 'risk'} else 1,0 if str(x.get('created','')).startswith('2026-03') else 1))

def expressions(row,roundno):
 f=row['field'];x=f'vec_avg({f})' if row['type']=='VECTOR' else f
 x=f'winsorize(ts_backfill({x},120),std=4)'
 w=[20,60,120,252,10][roundno//2]
 # Distribute structures in the first pass instead of waiting for an entire field sweep.
 k=(int(hashlib.sha256(f.encode()).hexdigest()[:8],16)+roundno)%12
 negative=bool(re.search(r'debt|leverage|risk|volatility|downward_revision',f));sgn='-' if negative else ''
 shapes=[f'group_rank({sgn}ts_delta({x},{w}),industry)',
 f'group_rank({sgn}ts_zscore({x},{w}),subindustry)',
 f'group_rank({sgn}ts_rank({x},{w}),industry)',
 f'group_zscore({sgn}ts_av_diff({x},{w}),industry)',
 f'group_rank({sgn}ts_scale({x},{w}),subindustry)',
 f'group_rank({sgn}ts_quantile({x},{w}),industry)',
 f'group_rank({sgn}ts_decay_linear({x},5),subindustry)',
 f'group_zscore({sgn}ts_mean({x},20),industry)',
 f'group_rank({"" if negative else "-"}ts_arg_max({x},{w}),industry)',
 f'group_rank({sgn}ts_av_diff({x},20),subindustry)',
 f'quantile({sgn}{x})',f'normalize({sgn}{x})']
 return shapes[k]

def main():
 global RUN,OUT
 ap=argparse.ArgumentParser();ap.add_argument('--dry-run',action='store_true');ap.add_argument('--once',action='store_true');ap.add_argument('--name',choices=['usa_d1_ra','usa_d1_opt'],default='usa_d1_opt');args=ap.parse_args()
 RUN=ROOT/('30_runs/smart_'+args.name)
 OUT=ROOT/('tracking/free_queue_main' if args.name=='usa_d1_ra' else 'tracking/free_queue_continuous');OUT.mkdir(exist_ok=True)
 max_active=5 if args.name=='usa_d1_ra' else 1
 lock=(OUT/'feeder.lock').open('w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 rows=candidates();(OUT/'eligible_fields.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
 print('ELIGIBLE',len(rows),'DATASETS',len({x['dataset'] for x in rows}),flush=True)
 if args.dry_run:
  for x in rows[:8]:print(x['field'],x['dataset'],expressions(x,0))
  return
 c=read(pathlib.Path.home()/'secrets/platform-brain.json');session=requests.Session();session.auth=(c.get('email') or c.get('username'),c['password']);del c
 session.post('https://api.worldquantbrain.com/authentication',timeout=35).raise_for_status()
 while True:
  state=read(RUN/'state.json',{})
  jobs_path=ROOT/('30_runs/wave_sm_'+args.name+'/jobs.jsonl')
  free_jobs=set()
  if jobs_path.exists():
   for line in jobs_path.open():
    job=json.loads(line)
    if job.get('free'):free_jobs.add(job['job'])
  running=set(state.get('inflight',{}));pending=set(state.get('pending',[]))
  active=sum(1 for f in state.get('families',{}).values()
   if f.get('source')=='ai_inject' and f.get('status')!='DONE'
   and f.get('stage') not in {'PC_WAIT','FINAL_WAIT'}
   and (set(f.get('stage_jobs',[])) & running or set(f.get('stage_jobs',[])) & pending & free_jobs))
  # Do not flood scheduler: at most two injected families active at once.
  if active<max_active:
   rows=candidates();done=set()
   journal=ROOT/'tracking/free_queue_continuous/queued.jsonl'
   if journal.exists():
    for line in journal.read_text().splitlines():done.add(json.loads(line)['key'])
   queued=0
   rejected=read(OUT/'metadata_rejected.json',{})
   for rnd in range(10):
    for row in rows:
     e=expressions(row,rnd);key=hashlib.sha256(e.encode()).hexdigest()
     if key in done:continue
     f=row['field']
     if time.time()-rejected.get(f,0)<21600:continue
     (OUT/'heartbeat.json').write_text(json.dumps({'time':datetime.datetime.now().astimezone().isoformat(),'checking':f,'active_injected':active,'mode':'free_only'}))
     r=session.get('https://api.worldquantbrain.com/data-fields',params={'instrumentType':'EQUITY','region':'USA','universe':'TOP3000','delay':1,'search':f,'limit':50},timeout=40)
     if r.status_code==429:time.sleep(max(60,float(r.headers.get('Retry-After') or 60)));break
     r.raise_for_status();meta=next((x for x in r.json().get('results',[]) if x.get('id')==f),None)
     if not meta or meta.get('alphaCount')!=0 or (meta.get('category') or {}).get('id') in {'other','pv'} or (meta.get('dataset') or {}).get('id')!=row['dataset'] or meta.get('type')!=row['type']:
      rejected[f]=time.time();(OUT/'metadata_rejected.json').write_text(json.dumps(rejected));continue
     directive={'op':'inject','dataset':row['dataset'],'field':f,'type':row['type'],'strong':bool(row.get('seed_expr')),'exprs':[e],'settings':{'decay':6,'neutralization':'SUBINDUSTRY','maxTrade':'ON'},'note':'free_queue_continuous: single-field change/relative anomaly; live alphaCount=0; not submission','by':'Codex'}
     ops=set(re.findall(r'\b([a-zA-Z_]\w*)\s*\(',e))
     allowed={x['name'] for x in read(ROOT/'tracking/continuous_theme_20261129/operators.json',[]) if 'REGULAR' in x.get('scope',[])}
     if ops-allowed:raise ValueError('Unverified operators: '+str(ops-allowed))
     error=P.validate_directive(directive)
     if error:raise ValueError(error)
     if not P.uses_only(e,set(read(ROOT/'foundation/free_fields_usa_top3000_d1.json',{})['zero_fields'])):raise ValueError('Not free-only')
     # Journal intent first: crash cannot accidentally enqueue duplicate expressions.
     with journal.open('a+') as h:
      fcntl.flock(h,fcntl.LOCK_EX);h.seek(0)
      if any(json.loads(line)['key']==key for line in h if line.strip()):continue
      h.write(json.dumps({'key':key,'time':datetime.datetime.now().astimezone().isoformat(),'queue':args.name,'directive':directive})+'\n');h.flush()
      with (RUN/'ai/directives.jsonl').open('a') as target:target.write(json.dumps(directive,ensure_ascii=False)+'\n')
     coverage=set()
     for line in journal.read_text().splitlines():
      for expr in json.loads(line)['directive']['exprs']:coverage.update(re.findall(r'\b([a-zA-Z_]\w*)\s*\(',expr))
     (OUT/'operator_diversity.json').write_text(json.dumps({'unique_operator_count':len(coverage),'operators':sorted(coverage),'policy':'simple expressions, diverse batch structures'},indent=2))
     print('QUEUED',f,'round',rnd,flush=True);queued+=1;done.add(key)
     if queued>=max_active-active:break
    if queued:break
  (OUT/'heartbeat.json').write_text(json.dumps({'time':datetime.datetime.now().astimezone().isoformat(),'eligible_fields':len(rows),'active_injected':active,'mode':'free_only','submit':False}))
  if args.once:return
  time.sleep(45)
if __name__=='__main__':
 while True:
  try:
   main();break
  except (requests.RequestException,OSError) as error:
   print('RETRY',type(error).__name__,flush=True);time.sleep(60)
