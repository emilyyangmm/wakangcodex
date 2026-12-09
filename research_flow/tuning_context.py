"""Task-specific parameter evidence, not a grid or a promise of performance."""
import json,time,re,math
from pathlib import Path
from .store import encode
from .knowledge import _snapshot
from .settings_catalog import SettingsCatalog,TUNABLE
from tools.jobkey import normalize_settings,job_key

def read(path):
 try:return json.loads(Path(path).read_text())
 except FileNotFoundError:return {}

def changes(a,b):
 return {k:{'before':a.get(k),'after':b.get(k)} for k in set(a)|set(b) if a.get(k)!=b.get(k)}

def verified_local_sc(root,alpha,region,now=None):
 """Only accept fresh complete measurements for the exact alpha/current pool."""
 now=time.time() if now is None else now
 if not alpha or not region:return None
 try:
  sc=read(Path(root)/'30_runs/delivery_watch/sc'/(alpha+'.json'));pool=read(Path(root)/'30_runs/delivery_watch/sc/pool.json')
  from tools.sc_refresh import pool_fingerprint,LC
  local=sc.get('local') or {};value=sc.get('value');expected=sc.get('expected')
  if sc.get('alpha')!=alpha or sc.get('region')!=region or sc.get('status')!='DONE':return None
  if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1:return None
  if type(expected) is not int or expected<=0 or not 0<=now-sc.get('at',0)<=21600:return None
  if local.get('compared')!=expected or local.get('unfetched')!=0 or local.get('uncomparable')!=0:return None
  if not pool or sc.get('pool_fingerprint')!=pool_fingerprint(pool,region):return None
  if expected!=len([aid for aid in LC.same_region(pool,region) if aid!=alpha]):return None
  return sc
 except (ValueError,TypeError,KeyError,OSError):return None

def verified_platform_pc(root,row,now=None):
 """Bind a completed local platform result to this exact expression and settings.

 Does not turn pending quota/data checks into PASS and grants no submission right.
 """
 from datetime import datetime
 now=time.time() if now is None else now
 aid=row.get('alpha');settings=row.get('settings') or {};region=settings.get('region')
 plans={'HKG':('hkg_d1_theme','hkg_d1_opt'),'USA':('usa_d1_ra','usa_d1_opt')}.get(region,())
 if not aid or not row.get('expr'):return None
 for plan in plans:
  path=Path(root)/('30_runs/smart_'+plan+'/state.json')
  try:
   state=read(path);items=state.get('checks') or {};check=items.get('pc:'+aid) or {};detail=(items.get('detail:'+aid) or {}).get('value') or {}
   value=check.get('value');at=datetime.fromisoformat(check.get('finished','')).timestamp()
   if not check.get('done') or check.get('alpha',aid)!=aid or type(value) not in (int,float) or not math.isfinite(value) or not -1<=value<=1:continue
   if not 0<=now-at<=21600 or detail.get('status')!='UNSUBMITTED' or detail.get('color')=='RED':continue
   if detail.get('code')!=row['expr'] or job_key(row['expr'],settings)!=job_key(detail['code'],detail.get('settings') or {}):continue
   return {'alpha':aid,'value':value,'at':at,'platform_result':check.get('platform_result'),'source':str(path),'jobkey':job_key(row['expr'],settings)}
  except (ValueError,TypeError,KeyError,OSError):continue
 return None


def build(s,record,settings,now=None,max_bytes=3000):
 now=time.time() if now is None else now;base=record.get('base') or {};expr=base.get('expr') or '';field=record.get('field') or '';alpha=base.get('alpha')
 directory=s.root/'tracking/official_simulation_options';schema=read(directory/'options.json');origin=read(directory/'source.json')
 if not schema:return {'status':'NO_OFFICIAL_OPTIONS','history':[],'submitted_examples':[]}
 source=_snapshot(s,directory/'options.json',{'schema':schema,'source':origin})
 try:options=SettingsCatalog(schema).snapshot(settings)
 except (ValueError,KeyError,TypeError):return {'status':'WAIT_SCOPE_OPTIONS','history':[],'submitted_examples':[]}
 result={'status':'AVAILABLE','official_source':source,'official_options':options,
         'options_age_seconds':max(0,round(now-origin.get('retrieved_at',0))),'history':[],'submitted_examples':[],
         'limits':'历史实验/已提交只是局部证据，不保证迁移有效；过期选项执行前实时复核；只改一个参数，保留原设置对照。'}
 from .regional_experience import retrieve
 result['regional_experience']=retrieve(s,field,settings,max_bytes=max(700,min(2400,max_bytes-1000)))
 if settings.get('region')=='HKG':
  from tools.dataset_supply import partner_regions
  metadata=(record.get('metadata') or {}).get(field) or {}
  result['arc_objective']={'stage':'HKG_FIRST','partner_regions_catalog_hint':partner_regions(s.root,field,record.get('dataset'),metadata.get('type')),
   'limits':'先香港优质候选完整核验，再核配对地区实时字段/池/D1与同构表达式回测；目录交集不等于跨区有信号或ARC合格，不假定倍数。'}
 # Local SC is evidence only when complete, current-pool-bound and fresh.
 sc=verified_local_sc(s.root,alpha,settings.get('region'),now)
 if sc:
  proof=_snapshot(s,'complete-local-sc:'+str(alpha),sc)
  result['local_sc']={'value':sc['value'],'limit':.7,'expected':sc['expected'],'compared':sc['expected'],'measured_at':sc['at'],'pool_fingerprint':sc['pool_fingerprint'],'binding':'VERIFIED_CURRENT_POOL_AT_PACKET_BUILD','top':(sc.get('local') or {}).get('top',[])[:2],'evidence':proof}
 pc=verified_platform_pc(s.root,dict(base,settings=settings),now)
 if pc:
  proof=_snapshot(s,'verified-platform-pc:'+str(alpha),pc)
  result['platform_pc']=dict(pc,evidence=proof)
 tables={r[0] for r in s.con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
 if {'history_jobs','history_results'}<=tables:
  jobs={}
  for row in s.con.execute("SELECT plan,jobkey,job,body FROM history_jobs WHERE json_extract(body,'$.case.expr')=? ORDER BY rowid DESC LIMIT 150",(expr,)):
   try:j=json.loads(row['body']);jobs[(row['plan'],row['jobkey'],row['job'])]=j
   except (ValueError,TypeError):pass
  observed=[];seen=set();baseline=normalize_settings(settings)
  if jobs:
   for row in s.con.execute('SELECT plan,body FROM history_results'):
    try:
     r=json.loads(row['body']);key=(row['plan'],r.get('jobkey'),r.get('job'));j=jobs.get(key)
     if not j or r.get('status') not in ('OK','REUSED') or r.get('mode')!='FULL' or key in seen:continue
     if job_key(expr,j['settings'])!=r.get('jobkey'):continue
     target=normalize_settings(j['settings']);diff=changes(baseline,target)
     if len(diff)!=1 or not set(diff)<=TUNABLE:continue
     if not all(type(r.get(k)) in (int,float) and math.isfinite(r[k]) for k in ('sharpe','fitness','turnover')):continue
     seen.add(key);proof=_snapshot(s,'parameter-history:'+r['jobkey'],{'job':j,'result':r})
     observed.append({'setting_change':diff,'metrics':{k:r.get(k) for k in ('sharpe','fitness','turnover')},'fails':r.get('fails'),'evidence':proof,'kind':'OBSERVED_ONE_SETTING; NOT_CAUSAL_PROOF'})
    except (ValueError,TypeError,KeyError):continue
  result['history']=sorted(observed,key=lambda r:r['metrics']['fitness'],reverse=True)[:3]
 doc=read(directory/'submitted_recent.json');submitted=[]
 if doc:
  proof=_snapshot(s,directory/'submitted_recent.json',doc)
  for a in doc.get('results',[]):
   st=a.get('settings') or {};code=(a.get('regular') or {}).get('code') or ''
   if a.get('status')!='ACTIVE' or st.get('region')!=settings.get('region') or st.get('delay')!=settings.get('delay'):continue
   same=bool(field and re.search(r'\b'+re.escape(field)+r'\b',code));near=any(a.get('id')==x[1] for x in (result.get('local_sc') or {}).get('top',[]))
   submitted.append((not same,not near,st.get('universe')==settings.get('universe'),{'alpha':a.get('id'),'settings':{k:st.get(k) for k in ('universe','neutralization','decay','truncation','maxTrade')},'metrics':{k:(a.get('is') or {}).get(k) for k in ('sharpe','fitness','turnover')},'same_field':same,'near_local_sc':near,'expression':code if same or near else None,'evidence':proof,'kind':'SUBMITTED_OBSERVATION_NOT_TRANSFER_PROOF'}))
  submitted.sort(key=lambda x:x[:3]);result['submitted_examples']=[x[3] for x in submitted[:2]]
 while len(encode(result).encode())>max_bytes and result['submitted_examples']:result['submitted_examples'].pop()
 while len(encode(result).encode())>max_bytes and result['history']:result['history'].pop()
 while len(encode(result).encode())>max_bytes and result['regional_experience']['examples']:result['regional_experience']['examples'].pop()
 return result
def attach_actual_experiments(record,view):
 """Bind each prior delta to the actual tested expression, not just its label."""
 import copy
 view=copy.deepcopy(view)
 prior=record.get('previous_experiment') or {}
 rows={r.get('alpha'):r for r in prior.get('results',[]) if isinstance(r,dict) and r.get('alpha')}
 for observation in view.get('observations',[]):
  row=rows.get(observation.get('alpha'))
  if not row or not isinstance(row.get('expr'),str):continue
  observation['tested_expr']=row['expr']
  observation['metrics']={k:row.get(k) for k in ('sharpe','fitness','turnover')}
 if rows and isinstance((prior.get('base') or {}).get('expr'),str):view['control_expr']=prior['base']['expr']
 return view

