"""Persistent bounded research/bridge coordinator; uses the existing simulator only."""
from __future__ import annotations
import argparse,fcntl,json,os,sys,tempfile,time
from pathlib import Path
from .bridge import Bridge,PlatformVerifier,Blocked,read,digest
from .store import Store,encode
from .knowledge import sync
from .live import run_round,repair_round
from .model import CodexClient,ModelError
from .sources import classify,read_source,local_admission

DEFAULT={'enabled':False,'target_plan':'usa_d1_opt','max_daily_jobs':16,'max_daily_research':6,'max_pending':12,'interval':60,'continuous_research':False}

def save(path,data):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_name(path.name+'.pending');tmp.write_text(encode(data));tmp.replace(path)

class Coordinator:
 def __init__(self,s,config,platform=None,client=None,clock=time.time):
  self.s=s;self.root=s.root;self.config={**DEFAULT,**config};self.clock=clock
  if self.config.get('enabled') is not True:self.config['enabled']=False
  for key,maximum in [('max_daily_jobs',16),('max_daily_research',24),('max_pending',12)]:
   if not isinstance(self.config[key],int) or not 1<=self.config[key]<=maximum:raise ValueError(key+' outside authorized bridge bounds')
  if type(self.config['continuous_research']) is not bool:raise ValueError('continuous_research must be boolean')
  self.client=client or CodexClient(Path(tempfile.gettempdir())/'brain-research-runtime')
  self.bridge=Bridge(s,platform or PlatformVerifier(self.root),self.client,self.config,clock=clock)
  self.out=self.root/'30_runs/research_flow/autopilot';self.out.mkdir(parents=True,exist_ok=True)
  self.s.con.executescript('''CREATE TABLE IF NOT EXISTS bridge_attempts(task INTEGER PRIMARY KEY,code TEXT,reason TEXT,tries INTEGER,next_at REAL);
   CREATE TABLE IF NOT EXISTS autonomous_research(id INTEGER PRIMARY KEY,task INTEGER,day TEXT,started REAL,finished REAL,state TEXT);
   CREATE TABLE IF NOT EXISTS bridge_task_sources(source INTEGER PRIMARY KEY,task INTEGER);
   CREATE TABLE IF NOT EXISTS source_review_health(lineage TEXT PRIMARY KEY,direction TEXT,rejections INTEGER,cool_until REAL);
   CREATE TABLE IF NOT EXISTS source_review_outcomes(task INTEGER PRIMARY KEY,state TEXT);
   CREATE TABLE IF NOT EXISTS source_admission(task INTEGER PRIMARY KEY,kind TEXT,reason TEXT,checked REAL);
   CREATE TABLE IF NOT EXISTS theme_admission(scope TEXT PRIMARY KEY,checked REAL,reason TEXT NOT NULL);
  ''')
 def _model_health(self):
  row=self.s.con.execute("SELECT value FROM config WHERE key='model_health'").fetchone()
  return json.loads(row[0]) if row else {}
 def _model_failure(self,error):
  old=self._model_health();n=int(old.get('consecutive_failures',0))+1 if error.retryable else 0
  base=1800 if error.code in ('MODEL_AUTH','MODEL_QUOTA','MODEL_CLI_UNAVAILABLE') else 60
  delay=min(1800,base*2**min(n-1,5)) if error.retryable else 0
  value={'code':error.code,'consecutive_failures':n,'next_probe_at':self.clock()+delay,'at':self.clock()}
  with self.s.con:
   self.s.con.execute("INSERT OR REPLACE INTO config VALUES('model_health',?)",(encode(value),))
  return value
 def _model_success(self):
  with self.s.con:self.s.con.execute("INSERT OR REPLACE INTO config VALUES('model_health',?)",(encode({'consecutive_failures':0,'next_probe_at':0,'last_success':self.clock()}),))
 def _valid_research_count(self):
  return self.s.con.execute("SELECT count(*) FROM autonomous_research WHERE day=? AND state!='BLOCKED_ModelError' AND state NOT LIKE 'MODEL_TRANSPORT_%' AND state NOT IN ('INTERRUPTED','INTERRUPTED_EXHAUSTED')",(self.bridge.quota_day(),)).fetchone()[0]
 def _attempt(self,tid):
  prior=self.s.con.execute('SELECT code FROM bridge_attempts WHERE task=?',(tid,)).fetchone()
  if prior and prior[0]=='MODEL_OUTPUT_TERMINAL':return {'task':tid,'state':'BLOCKED_EXECUTION_FORMAT'}
  if self._model_health().get('next_probe_at',0)>self.clock():return {'task':tid,'state':'WAIT_MODEL_BACKOFF'}
  try:
   result=self.bridge.publish(tid)
   with self.s.con:self.s.con.execute('DELETE FROM bridge_attempts WHERE task=?',(tid,))
   return {'task':tid,'state':result['state']}
  except ModelError as exc:
   if not exc.retryable:
    n=self.s.con.execute("SELECT count(*) FROM events WHERE task=? AND kind='execution_model_output_error'",(tid,)).fetchone()[0]+1
    code='MODEL_OUTPUT_TERMINAL' if n>=2 else 'MODEL_OUTPUT_RETRY'
    with self.s.con:
     self.s.event(tid,'execution_model_output_error',{'attempt':n,'code':code})
     self.s.con.execute('INSERT OR REPLACE INTO bridge_attempts VALUES(?,?,?,?,?)',(tid,code,'执行复核格式错误；最多重试一次',n,self.clock()+(10**9 if n>=2 else 60)))
    return {'task':tid,'state':'BLOCKED_EXECUTION_FORMAT' if n>=2 else 'WAIT_EXECUTION_FORMAT','code':code}
   health=self._model_failure(exc)
   with self.s.con:
    old=self.s.con.execute('SELECT tries FROM bridge_attempts WHERE task=?',(tid,)).fetchone()
    self.s.con.execute('INSERT OR REPLACE INTO bridge_attempts VALUES(?,?,?,?,?)',(tid,exc.code,str(exc),old[0]+1 if old else 1,max(health['next_probe_at'],self.clock()+60)))
   return {'task':tid,'state':'WAIT_MODEL_BACKOFF','code':exc.code}
  except (Blocked,ValueError,OSError) as exc:
   code=getattr(exc,'code','WAIT_TECHNICAL');old=self.s.con.execute('SELECT tries FROM bridge_attempts WHERE task=?',(tid,)).fetchone();tries=(old[0]+1) if old else 1
   waiting=code.startswith('WAIT_') or code in ('PAUSED','DISABLED')
   next_at=self.clock()+(min(1800,300*tries) if waiting else 86400)
   with self.s.con:
    self.s.con.execute('INSERT OR REPLACE INTO bridge_attempts VALUES(?,?,?,?,?)',(tid,code,str(exc)[:600],tries,next_at))
    self.s.event(tid,'bridge_blocked',{'code':code,'reason':str(exc)[:600],'retry_at':next_at})
   # One bounded correction per rejected execution input; preserve the approved research.
   task=self.s.task(tid);attempt=int(task['payload'].get('execution_repair',0))
   if not waiting and code not in ('EVIDENCE','PROVENANCE','REVIEW','EXCLUDED','RED','SCOPE') and attempt<1:
    payload=dict(task['payload'],bridge_target_plan=self.bridge.plan,execution_repair=attempt+1,
      repair_of=tid,review_feedback='执行前核验退回：'+str(exc)[:450],
      goal='修正执行前核验退回原因；必须完整FASTEXPR，最多3新变体+完整对照；不要绕过规则：'+str(exc)[:450])
    self.s.add_task('bridge-execution-repair:'+str(tid),'depth',task['direction'],payload)
   return {'task':tid,'state':'WAITING' if waiting else 'BLOCKED','code':code,'reason':str(exc)[:600]}
 def _ensure_transport_retry(self,tid):
  task=self.s.task(tid);attempt=int(task['payload'].get('transport_retries',0))
  if attempt>=2:
   if task['payload'].get('healthy_transport_recovery'):return None
   event=self.s.con.execute("SELECT max(at) FROM events WHERE task=? AND kind='autopilot_model_error'",(tid,)).fetchone()[0]
   healthy=self._model_health().get('last_success',0)
   if event is None or healthy<=event:return None
   key='model-transport-healthy-recovery:'+str(tid)
   return self.s.add_task(key,'depth',task['direction'],dict(task['payload'],transport_retries=0,healthy_transport_recovery=True))
  payload=dict(task['payload'],transport_retries=attempt+1)
  return self.s.add_task('model-transport-retry:'+str(tid),'depth',task['direction'],payload)
 def _ensure_context_retry(self,tid):
  task=self.s.task(tid);p=task['payload'];epoch='compact32-review36-v2-optional-catalog'
  for key in ('context-retry:'+str(tid)+':'+epoch,'context-retry:'+str(tid)):
   existing=self.s.con.execute('SELECT id FROM tasks WHERE key=?',(key,)).fetchone()
   if existing:return existing[0]
  if p.get('context_retry_epoch')==epoch and int(p.get('context_retries',0))>=1:return None
  return self.s.add_task('context-retry:'+str(tid)+':'+epoch,task['role'],task['direction'],dict(p,context_retries=1,context_retry_epoch=epoch))
 def _recover_compiler_sources(self):
  """Recover a small number of technical compiler failures, never economic rejections."""
  version='typed-axis-shape-v1';created=[]
  active=self.s.con.execute("SELECT count(*) FROM tasks WHERE state IN ('QUEUED','RUNNING','REVIEW_PENDING') AND json_extract(payload,'$.compiler_recovery_version')=? AND json_extract(payload,'$.bridge_target_plan')=?",(version,self.bridge.plan)).fetchone()[0]
  if active>=2:return created
  reasons=('proposal object required','each variant must reference a diagnosed repair axis','missing repair axis is ambiguous; cannot infer','research context exceeds budget','research essential context exceeds','audit essential evidence exceeds')
  state=read(self.bridge.run/'state.json',{}) or {};blacklist=set();path=self.root/'foundation/blacklist.txt'
  if path.exists():blacklist={x.split('#')[0].strip() for x in path.read_text().splitlines() if x.split('#')[0].strip()}
  from tools.jobkey import job_key
  from .signal_feed import _excluded
  excluded=_excluded(self.root)
  rows=self.s.con.execute("SELECT t.id FROM tasks t JOIN directions d ON d.key=t.direction WHERE t.state='BLOCKED' AND d.cool_until<=? ORDER BY t.id DESC",(self.clock(),)).fetchall()
  for row in rows:
   task=self.s.task(row[0]);p=task['payload']
   if p.get('compiler_recovery_version')==version or p.get('bridge_target_plan') not in (None,self.bridge.plan):continue
   event=self.s.con.execute("SELECT body FROM events WHERE task=? AND kind='live_round_blocked' ORDER BY id DESC LIMIT 1",(task['id'],)).fetchone()
   why=json.loads(event[0]).get('reason','') if event else ''
   if not any(x in why for x in reasons):continue
   raw,error=read_source(self.s,task);base=raw.get('base') or {}
   settings={**(raw.get('settings') or {}),**(base.get('settings') or {}),**(p.get('settings') or {}),'simulationMode':'FULL'}
   if settings.get('region')!=self.config.get('region','USA'):continue
   if error or base.get('alpha') in excluded or not classify(raw)['user_quality']['has_signal'] or local_admission(task,raw,settings,state,blacklist):continue
   cool=self.s.con.execute('SELECT max(cool_until) FROM source_review_health WHERE lineage=? OR direction=?',(self._source_lineage(task),task['direction'])).fetchone()[0] or 0
   if cool>self.clock():continue
   from .tuning_policy import route
   from .tuning_context import verified_local_sc
   if not route(base,verified_local_sc(self.root,base.get('alpha'),settings.get('region'),self.clock()))['research_allowed']:continue
   key='compiler-recovery:'+version+':'+job_key(base['expr'],settings)
   if self.s.con.execute('SELECT 1 FROM tasks WHERE key=?',(key,)).fetchone():continue
   payload=dict(p,compiler_retry_of=task['id'],compiler_recovery_version=version,purposeful_tuning_v2=True,diagnosis_required=True,bridge_target_plan=self.bridge.plan,settings=settings)
   tid=self.s.add_task(key,task['role'],task['direction'],payload);created.append(tid)
   if active+len(created)>=2:break
  return created
 def _recover_research(self):
  # Older context failures must not permanently lose an otherwise valid seed.
  # One retry per actual context-code version; never retry economic rejection.
  rows=self.s.con.execute("SELECT DISTINCT r.task FROM autonomous_research r JOIN tasks t ON t.id=r.task WHERE r.state='BLOCKED_MODEL_OUTPUT' AND t.state='BLOCKED'").fetchall()
  for row in rows:
   event=self.s.con.execute("SELECT body FROM events WHERE task=? AND kind='live_round_blocked' ORDER BY id DESC LIMIT 1",(row[0],)).fetchone()
   reason=(json.loads(event[0]).get('reason','') if event else '')
   if 'context exceeds budget' in reason or 'evidence exceeds 32KB' in reason:self._ensure_context_retry(row[0])
  for row in self.s.con.execute("SELECT DISTINCT task FROM autonomous_research r WHERE state LIKE 'MODEL_TRANSPORT_%' AND NOT EXISTS (SELECT 1 FROM tasks t WHERE t.key='model-transport-retry:'||r.task)").fetchall():
   self._ensure_transport_retry(row[0])
  # The outer process lock ensures no other coordinator can own these unfinished rows.
  for row in self.s.con.execute("SELECT * FROM autonomous_research r WHERE state='RUNNING' OR (state='INTERRUPTED' AND NOT EXISTS (SELECT 1 FROM tasks t WHERE t.key='autopilot-recovery:'||r.task))").fetchall():
   task=self.s.task(row['task']);p=task['payload'];recover=int(p.get('autopilot_recoveries',0))
   if task['state']=='APPROVED':
    try:self.bridge._authorize(task['id']);complete=True
    except (Blocked,ValueError):complete=False
    if complete:
     with self.s.con:self.s.con.execute("UPDATE autonomous_research SET state='APPROVED_RECOVERED',finished=? WHERE id=?",(self.clock(),row['id']))
     continue
   if task['state']=='REJECTED':
    with self.s.con:self.s.con.execute("UPDATE autonomous_research SET state='REJECTED_RECOVERED',finished=? WHERE id=?",(self.clock(),row['id']))
    continue
   with self.s.con:
    if task['state'] in ('RUNNING','REVIEW_PENDING'):
     self.s.con.execute("UPDATE tasks SET state='BLOCKED',lease=NULL,claim_token=NULL WHERE id=?",(task['id'],))
    self.s.con.execute("UPDATE autonomous_research SET state=?,finished=? WHERE id=?",('INTERRUPTED' if recover<2 else 'INTERRUPTED_EXHAUSTED',self.clock(),row['id']))
    self.s.event(task['id'],'autopilot_interrupted',{'original_state':task['state'],'requires_fresh_research_and_review':True})
   if recover<2:
    payload=dict(p,bridge_target_plan=self.bridge.plan,autopilot_recoveries=recover+1)
    self.s.add_task('autopilot-recovery:'+str(task['id']),'depth',task['direction'],payload)
 def _research_budget(self,tid):
  if not self.config['continuous_research'] and self.bridge.daily_jobs()>=self.config['max_daily_jobs']:return 'WAIT_DAILY_BRIDGE_LIMIT'
  if self.bridge.outstanding()>=self.config['max_pending']:return 'WAIT_QUEUE'
  if self.bridge.paid_left()>0:return None
  # With no paid quota, research only a freshly verified free field and free baseline.
  task=self.s.task(tid);p=task['payload'];st=p.get('settings') or {}
  scope=(str(st.get('region','USA')).lower(),str(st.get('universe','TOP3000')).lower(),st.get('delay',1))
  info=read(self.root/f'foundation/free_fields_{scope[0]}_{scope[1]}_d{scope[2]}.json',{}) or {}
  import datetime
  day=datetime.datetime.fromtimestamp(self.clock(),datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d')
  free=set(info.get('zero_fields',[])) if info.get('valid_through','')>=day else set()
  field=p.get('field');st=p.get('settings') or {}
  if st.get('region')!=self.config.get('region','USA') or st.get('delay')!=1:return 'WAIT_BUDGET'
  if field not in free:return 'WAIT_BUDGET'
  from .bridge import fields_of,P
  source=self.s.con.execute('SELECT path FROM evidence WHERE id=?',(p.get('source_evidence'),)).fetchone()
  raw=read(Path(source[0]),{}) if source else {};raw=raw.get('record',raw);base=(raw.get('base') or {}).get('expr')
  if not base or not P.uses_only(base,free):return 'WAIT_BUDGET'
  meta=self.bridge.platform.field(field,p.get('settings') or {})
  if meta.get('id')!=field or meta.get('alphaCount')!=0:return 'WAIT_BUDGET'
  return None
 def _source_lineage(self,task):
  p=task['payload']
  return p.get('source_lineage') or self.bridge.plan+':'+task['direction']+':'+str(p.get('source_evidence') or task['id'])
 def _sync_source_reviews(self):
  # Review failure is a process outcome, never an economic no-improvement result.
  rows=self.s.con.execute("SELECT t.id FROM tasks t LEFT JOIN source_review_outcomes o ON o.task=t.id WHERE t.role IN ('depth','breadth') AND t.state IN ('APPROVED','REJECTED') AND o.task IS NULL ORDER BY t.id").fetchall()
  with self.s.con:
   for row in rows:
    task=self.s.task(row[0]);lineage=self._source_lineage(task)
    previous=self.s.con.execute('SELECT rejections FROM source_review_health WHERE lineage=?',(lineage,)).fetchone()
    n=(previous[0] if previous else 0)+1 if task['state']=='REJECTED' else 0
    until=self.clock()+21600 if n>=2 else 0
    self.s.con.execute('INSERT OR REPLACE INTO source_review_health VALUES(?,?,?,?)',(lineage,task['direction'],n,until))
    self.s.con.execute('INSERT INTO source_review_outcomes VALUES(?,?)',(task['id'],task['state']))
 def _research_counts(self):
  counts={'reviewed':0,'approved':0,'rejected':0,'format_failures':0,'transport_failures':0,'legacy_unknown':0,'running':0,'interrupted':0,'other_technical':0,'quality_repair':0,'exploration':0,'signal_amplification':0}
  for row in self.s.con.execute('SELECT r.state,t.payload FROM autonomous_research r JOIN tasks t ON t.id=r.task WHERE r.day=?',(self.bridge.quota_day(),)):
   state=row['state']
   if state in ('APPROVED','APPROVED_RECOVERED','REJECTED','REJECTED_RECOVERED'):
    counts['reviewed']+=1;counts['approved' if state.startswith('APPROVED') else 'rejected']+=1
    kind=json.loads(row['payload']).get('research_kind')
    if kind=='QUALITY_REPAIR':counts['quality_repair']+=1
    elif kind=='EXPLORATION':counts['exploration']+=1
    elif kind=='SIGNAL_AMPLIFICATION':counts['signal_amplification']+=1
   elif state=='BLOCKED_ModelError':counts['legacy_unknown']+=1
   elif state.startswith('MODEL_TRANSPORT_'):counts['transport_failures']+=1
   elif state=='BLOCKED_MODEL_OUTPUT':counts['format_failures']+=1
   elif state=='RUNNING':counts['running']+=1
   elif state.startswith('INTERRUPTED'):counts['interrupted']+=1
   else:counts['other_technical']+=1
  counts['charged_rounds']=self._valid_research_count()
  return counts
 def _research_candidates(self):
  tasks=self.s.con.execute("SELECT t.id,c.last_claim cohort_claim,d.last_claim direction_claim FROM tasks t JOIN directions d ON d.key=t.direction JOIN cohorts c ON c.key=t.cohort WHERE t.state='QUEUED' AND t.role IN ('depth','breadth') AND d.cool_until<=?",(self.clock(),)).fetchall()
  sources={r[0] for r in self.s.con.execute('SELECT source FROM bridge_task_sources')}
  plan=read(self.bridge.run/'plan.json',{}) or {};items=[]
  from .user_marks import UserMarks
  marks=UserMarks(self.s)
  from tools.jobkey import job_key
  active_controls=set();completed_controls=set()
  for h in self.s.con.execute("SELECT manifest FROM simulation_handoffs WHERE target_plan=? AND state IN ('PREPARED','QUEUED','ACCEPTED','RUNNING','TECHNICAL_PENDING')",(self.bridge.plan,)):
   manifest=json.loads(h[0])
   active_controls.update(c['jobkey'] for c in manifest.get('new',[])+manifest.get('reused',[]) if c.get('role')=='control' and c.get('jobkey'))
  for h in self.s.con.execute("SELECT h.manifest FROM simulation_handoffs h JOIN bridge_feedback f ON f.handoff=h.id WHERE h.target_plan=? AND h.state IN ('COMPLETED','REUSED')",(self.bridge.plan,)):
   manifest=json.loads(h[0]);completed_controls.update(c['jobkey'] for c in manifest.get('new',[])+manifest.get('reused',[]) if c.get('role')=='control' and c.get('jobkey'))
  # Reserve every fourth reviewed opportunity for pending strong signals when repairs exist.
  exploration_turn=self._research_counts()['reviewed']%4==3
  for row in tasks:
   task=self.s.task(row['id']);p=task['payload'];target=p.get('bridge_target_plan')
   if (p.get('settings') or {}).get('region','USA')!=self.config.get('region','USA'):continue
   if target and target!=self.bridge.plan:continue
   if p.get('tuning_stage') in ('WAIT_VARIANT_SC','RETIRE_ORIGINAL'):continue
   if not target and (task['role']!='depth' or task['id'] in sources or not p.get('source_evidence') or not p.get('field')):continue
   cool=self.s.con.execute('SELECT max(cool_until) FROM source_review_health WHERE lineage=? OR direction=?',(self._source_lineage(task),task['direction'])).fetchone()[0] or 0
   if cool>self.clock():continue
   raw,error=read_source(self.s,task)
   from tools.anomaly_audit import attach
   base=raw.get('base') or {}
   raw=dict(raw,base=attach(self.root,dict(base,settings={**(raw.get('settings') or {}),**(base.get('settings') or {})})));info=classify(raw)
   from .tuning_policy import route as tuning_route
   from .tuning_context import verified_local_sc,verified_platform_pc
   base=dict(raw.get('base') or {});base['fails']=list(dict.fromkeys([*(base.get('fails') or []),*info['fails'],*info['correlation_fails']]))
   measured_sc=verified_local_sc(self.root,base.get('alpha'),(p.get('settings') or {}).get('region'),self.clock())
   measured_pc=verified_platform_pc(self.root,base,self.clock()) if measured_sc else None
   policy=tuning_route(base,measured_sc,measured_pc)
   if policy['stage'] in ('RETIRE_ORIGINAL','WAIT_SC','WAIT_PC','FINAL_REVIEW'):
    continue
   mark=marks.lookup(info.get('alpha'),self.clock())
   if mark.get('excluded') or ((raw.get('base') or {}).get('color')=='RED' and not mark):continue
   info['user_mark']=mark
   settings={**(plan.get('settings') or {}),**(p.get('settings') or {}),'simulationMode':'FULL'}
   try:
    baseline_key=job_key(info['baseline'],settings) if info.get('baseline') else None
    if baseline_key in active_controls or (baseline_key in completed_controls and not p.get('bridge_generation')):continue
   except (ValueError,TypeError):continue
   kind=info['kind'];priority={'QUALITY_REPAIR':0,'EXPLORATION':1,'CORRELATION_PENDING':2,'TECHNICAL_PENDING':3}[kind]
   if exploration_turn and kind=='CORRELATION_PENDING' and info['strong']:priority=-1
   if info.get('user_quality',{}).get('needs_amplification'):priority=-3 if exploration_turn and kind=='CORRELATION_PENDING' else -2
   if mark.get('priority'):priority=(-6 if kind=='QUALITY_REPAIR' else -5) if mark['color']=='BLUE' else -4
   # Concrete correction/real feedback stays ahead within its evidence class.
   correction=0 if p.get('repair_of') or p.get('bridge_generation',0)>0 else 1
   try:
    weighted=dict(task,payload=dict(p,settings=settings,expr=info.get('baseline')))
    penalty=self.evolution.learning.selection_penalty(weighted,self.clock()) if hasattr(self,'evolution') else 0
   except Exception:penalty=0
   target_gap=sum(info.get('user_quality',{}).get('gap_values',{}).values()) if info.get('user_quality',{}).get('needs_amplification') else 10
   constraint_order=0 if kind=='QUALITY_REPAIR' else 1
   key=(priority,correction,target_gap,constraint_order,penalty,-info['at'],row['cohort_claim'],row['direction_claim'],task['id'])
   items.append((key,task,raw,info,settings,error))
  return sorted(items,key=lambda item:item[0])
 def _next_task(self):
  # Compatibility for read-only callers; production uses the admitted selection below.
  candidates=self._research_candidates()
  return candidates[0][1]['id'] if candidates else None
 def _theme_admission(self,field,settings,can_probe):
  """Share bounded negative probes across tasks, never infer a positive pass."""
  from tools.theme_catalog import load_catalog
  def scope_key():
   tid=(load_catalog(self.root,settings).get('theme') or {}).get('id')
   return encode([tid,field,{k:settings.get(k) for k in ('instrumentType','region','universe','delay')}]) if tid else None
  key=scope_key()
  prior=self.s.con.execute('SELECT checked,reason FROM theme_admission WHERE scope=?',(key,)).fetchone() if key else None
  if prior:
   ttl=3600 if prior['reason']=='WAIT_THEME_FIELD' else 300
   if 0<=self.clock()-prior['checked']<ttl:return prior['reason'],False
  if not can_probe:return 'WAIT_THEME_METADATA_BUDGET',False
  try:reason=None if self.bridge.platform.theme_field(field,settings) else 'WAIT_THEME_FIELD'
  except (ValueError,OSError):reason='WAIT_THEME_METADATA'
  key=scope_key()  # Official refresh can change the active theme.
  if key and reason:
   with self.s.con:self.s.con.execute('INSERT OR REPLACE INTO theme_admission VALUES(?,?,?)',(key,self.clock(),reason))
  return reason,True
 def _select_research_task(self):
  self._sync_source_reviews();self._selection_wait='WAIT_RESEARCH_SOURCE'
  state=read(self.bridge.run/'state.json',{}) or {};blacklist=set()
  path=self.root/'foundation/blacklist.txt'
  if path.exists():blacklist={line.split('#')[0].strip() for line in path.read_text().splitlines() if line.split('#')[0].strip()}
  checked_free=0;checked_marks=0;checked_theme=0
  from .user_marks import UserMarks
  marks=UserMarks(self.s)
  for _,task,raw,info,settings,error in self._research_candidates():
   reason=error or local_admission(task,raw,settings,state,blacklist)
   if reason:
    with self.s.con:self.s.con.execute('INSERT OR REPLACE INTO source_admission VALUES(?,?,?,?)',(task['id'],info['kind'],reason,self.clock()))
    continue
   # Clone only an admitted source; waiting paid heads must not spawn or block free work.
   if self.bridge.paid_left()<=0:
    prior=self.s.con.execute('SELECT reason,checked FROM source_admission WHERE task=?',(task['id'],)).fetchone()
    if prior and prior['reason'] in ('WAIT_FREE_METADATA','WAIT_BUDGET') and self.clock()-prior['checked']<300:
     self._selection_wait=prior['reason'];continue
    import datetime
    snapshot=read(self.root/'foundation/free_fields_usa_top3000_d1.json',{}) or {}
    day=datetime.datetime.fromtimestamp(self.clock(),datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d')
    free=set(snapshot.get('zero_fields',[])) if snapshot.get('valid_through','')>=day else set()
    from .bridge import P
    if task['payload'].get('field') not in free or not P.uses_only(info['baseline'],free):reason='WAIT_BUDGET'
    elif checked_free>=2:reason='WAIT_FREE_METADATA_BUDGET'
    else:
     checked_free+=1
     try:
      meta=self.bridge.platform.field(task['payload']['field'],settings)
      reason=None if meta.get('id')==task['payload']['field'] and meta.get('alphaCount')==0 else 'WAIT_BUDGET'
     except (ValueError,OSError):reason='WAIT_FREE_METADATA'
   if not reason and (read(self.bridge.run/'plan.json',{}) or {}).get('theme_required'):
    from tools.theme_catalog import allows
    if not allows(self.root,settings,[task['payload']['field']],self.clock()):
     reason,probed=self._theme_admission(task['payload']['field'],settings,checked_theme<1)
     checked_theme+=int(probed)
     if not probed and reason:
      self._selection_wait=reason;continue
   with self.s.con:self.s.con.execute('INSERT OR REPLACE INTO source_admission VALUES(?,?,?,?)',(task['id'],info['kind'],reason,self.clock()))
   if reason:self._selection_wait=reason;continue
   if info.get('alpha'):
    if checked_marks>=2:self._selection_wait='WAIT_MARKS_BUDGET';continue
    checked_marks+=1
    try:
     detail=self.bridge.platform.detail(info['alpha'])
     if detail.get('id')!=info['alpha']:raise ValueError('source alpha mismatch')
     marks.observe(detail,self.clock());info['user_mark']=marks.lookup(info['alpha'],self.clock())
    except (ValueError,OSError):
     self._selection_wait='WAIT_SOURCE_MARK';continue
    if info['user_mark'].get('excluded'):
     with self.s.con:self.s.con.execute('INSERT OR REPLACE INTO source_admission VALUES(?,?,?,?)',(task['id'],info['kind'],'USER_RED',self.clock()))
     continue
   p=task['payload'];kind='QUALITY_REPAIR' if info['kind']=='QUALITY_REPAIR' else 'EXPLORATION'
   amplification=info.get('user_quality',{}).get('needs_amplification',False)
   goal=('仅针对当前baseline alpha原始明确失败项做单变量修复：'+encode(info['fails'])) if kind=='QUALITY_REPAIR' else '这是有信号字段的新机制探索，不是已确认失败修复。SC/PC待核不得说成超限，不据未知读数调参。'
   if amplification:
    kind='SIGNAL_AMPLIFICATION'
    goal='放大真实信号，双2优选，普通RA1.58/1.0与完整门禁不降线；到双2差距：'+encode(info['user_quality']['gap_values'])+'。按字段语义首选1条完整变体，有依据最多3条；不为凑数量猜字段。说明主卡点、代价和否定条件；姓名/标识不作数值信号。未知SC/PC不据其调参。'
   if p.get('switch_hypothesis'):goal+=' 已连续两轮无质量进步，本轮须换信息提取结构，或验证一个有机制依据且未测过的同式单设置假设；不重复已有窗口或设置。'
   mark=info.get('user_mark') or {}
   if mark.get('color')=='PURPLE':goal+=' 用户标紫：优先把换手调到15%至30%，说明换手变化与Sharpe/Fitness/margin的权衡；不要仅为入带损害信号。这是调优目标，不是所有RA的通用硬门禁。'
   elif mark.get('color')=='BLUE':goal+=' 用户标蓝：优先修复接近达标的指标并继续放大信号。'
   from .tuning_policy import task_goal
   from .tuning_context import verified_local_sc,verified_platform_pc
   goal=task_goal(p,raw.get('base') or {},verified_local_sc(self.root,(raw.get('base') or {}).get('alpha'),settings.get('region'),self.clock()),goal,verified_platform_pc(self.root,raw.get('base') or {},self.clock()))
   if self.config.get('theme_objective'):goal+=' 当前主题目标：'+str(self.config['theme_objective'])
   payload=dict(p,user_mark=mark,signal_amplification=amplification,quality_target={'sharpe':2.0,'fitness':2.0},settings=settings,bridge_target_plan=self.bridge.plan,bridge_generation=p.get('bridge_generation',0),source_class=info['kind'],research_kind=kind,source_alpha=info['alpha'],confirmed_fails=info['fails'],source_lineage=self._source_lineage(task),diagnosis_required=True,goal=goal+'；最多3条完整FASTEXPR变体与完整baseline_expr；历史原式及指标不得静默改写。'+('；逐项回应既有审查反馈。' if p.get('repair_of') else ''))
   if p.get('bridge_target_plan')==self.bridge.plan:
    with self.s.con:self.s.con.execute("UPDATE tasks SET payload=? WHERE id=? AND state='QUEUED'",(encode(payload),task['id']))
    return task['id']
   tid=self.s.add_task('bridge-research:'+str(task['id']),'depth',task['direction'],payload)
   with self.s.con:self.s.con.execute('INSERT OR IGNORE INTO bridge_task_sources VALUES(?,?)',(task['id'],tid))
   return tid
  return None
 def tick(self,research=True):
  now=self.clock();status={'at':now,'pid':os.getpid(),'target_plan':self.bridge.plan,'enabled':bool(self.config['enabled']),'actions':[],'simulation_requests_by_this_process':0,'auto_submit':False}
  if not self.config['enabled'] or self.s.paused():status['state']='PAUSED';return self._report(status)
  # Local learning continues even when model research budget is waiting.
  try:
   from .evolution import Evolution
   if not hasattr(self,'evolution'):self.evolution=Evolution(self.s)
   status['evolution']=self.evolution.refresh(now=now)
  except Exception as exc:status['evolution']={'status':'WAIT_LOCAL_EVIDENCE','error_type':type(exc).__name__}
  try:
   from .user_marks import UserMarks
   marks=UserMarks(self.s);status['user_marks']=marks.refresh(self.bridge.platform,now)
   status['user_mark_sources']=marks.ingest()
  except Exception as exc:status['user_marks']={'status':'WAIT_MARKS','error_type':type(exc).__name__}
  self._recover_research()
  status['compiler_recovered']=self._recover_compiler_sources()
  status['reconciled']=[{'task':r['task'],'state':r['state']} for r in self.bridge.reconcile()]
  status['tuning_routes']=self.bridge.refresh_tuning_routes()
  worker=read(self.bridge.run/'watchdog_heartbeat.json',{}) or {}
  if now-worker.get('ts',0)>600:
   status['state']='WAIT_WORKER';return self._report(status)
  state=read(self.bridge.run/'state.json',{}) or {}
  if (state.get('ai') or {}).get('paused'):status['state']='WAIT_WORKER_PAUSED';return self._report(status)
  outstanding=self.bridge.outstanding(state);status['outstanding_jobs']=outstanding
  # Synchronize source evidence and actual result feedback before asking the model.
  source_plans=self.config.get('source_plans') or ['usa_d1_ra',self.bridge.plan]
  sync(self.s,source_plans)
  from tools.anomaly_audit import refresh as audit_activity
  status['anomaly_audit']=audit_activity(self.root,source_plans,self.bridge.platform,now,max_requests=1)
  from .signal_feed import sync_signals
  status['signal_feed']=sync_signals(self.s,source_plans,max_new=8,now=now)
  health=self._model_health()
  if health.get('next_probe_at',0)>now:
   status.update(state='WAIT_MODEL_BACKOFF',model_health=health);return self._report(status)
  pending=self.s.con.execute('''SELECT t.id FROM tasks t LEFT JOIN simulation_handoffs h ON h.task=t.id AND h.target_plan=?
    LEFT JOIN bridge_attempts a ON a.task=t.id WHERE t.state='APPROVED'
    AND (h.id IS NULL OR h.state='PREPARED') AND (a.task IS NULL OR a.next_at<=?) AND (a.code IS NULL OR a.code!='MODEL_OUTPUT_TERMINAL')
    AND (?=0 OR h.state='PREPARED') ORDER BY t.id LIMIT 3''',(self.bridge.plan,now,int(outstanding>=self.config['max_pending']))).fetchall()
  for row in pending:
   outcome=self._attempt(row[0]);status['actions'].append(outcome)
   if outcome['state']=='QUEUED':status['state']='QUEUED';return self._report(status)
   if outcome['state'] in ('WAIT_MODEL_BACKOFF','WAIT_EXECUTION_FORMAT'):
    status.update(state=outcome['state'],model_health=self._model_health());return self._report(status)
  if not research:status['state']='RECONCILED';return self._report(status)
  if self.bridge.outstanding()>=self.config['max_pending']:status['state']='WAIT_QUEUE';return self._report(status)
  day=self.bridge.quota_day();count=self._valid_research_count()
  if not self.config['continuous_research'] and count>=self.config['max_daily_research']:status['state']='WAIT_RESEARCH_DAILY_LIMIT';return self._report(status)
  if not self.config['continuous_research'] and self.bridge.daily_jobs()>=self.config['max_daily_jobs']:status['state']='WAIT_DAILY_BRIDGE_LIMIT';return self._report(status)
  tid=self._select_research_task()
  if tid is None and self.config.get('region')=='HKG':
   from .historical_feed import replenish
   status['historical_feed']=replenish(self.s,self.bridge.platform,'HKG',self.bridge.plan,self.clock())
   if status['historical_feed'].get('state')=='QUEUED':tid=self._select_research_task()
  if tid is None:status['state']=self._selection_wait;return self._report(status)
  with self.s.con:
   cur=self.s.con.execute('INSERT INTO autonomous_research(task,day,started,state) VALUES(?,?,?,?)',(tid,day,now,'RUNNING'));rid=cur.lastrowid
  status.update(state='RESEARCHING',research_task=tid);self._report(status)
  try:
   result=run_round(self.s,self.client,task_id=tid)
   with self.s.con:self.s.con.execute('UPDATE autonomous_research SET finished=?,state=? WHERE id=?',(self.clock(),result['state'],rid))
   self._model_success()
   status['research_result']={'task_id':tid,'state':result['state']}
   if result['state']=='APPROVED':status['actions'].append(self._attempt(tid))
   elif result['state']=='REJECTED':
    parent=self.s.task(tid);attempt=int(parent['payload'].get('repair_attempt',0))+1
    if attempt<=1:
     review=self.s.con.execute('SELECT note FROM reviews WHERE task=? ORDER BY id DESC LIMIT 1',(tid,)).fetchone()
     payload=dict(parent['payload'],repair_of=tid,repair_attempt=attempt,review_feedback=review[0] if review else '需重新核对证据')
     self.s.add_task('autopilot-review-repair:'+str(tid),'depth',parent['direction'],payload)
   self._sync_source_reviews()
   status['state']='CYCLE_COMPLETE'
  except ModelError as exc:
   health=self._model_failure(exc)
   kind='MODEL_TRANSPORT_'+exc.code if exc.retryable else 'BLOCKED_MODEL_OUTPUT'
   with self.s.con:
    self.s.con.execute('UPDATE autonomous_research SET finished=?,state=? WHERE id=?',(self.clock(),kind,rid))
    self.s.event(tid,'autopilot_model_error',{'code':exc.code,'retry_at':health['next_probe_at']})
   if exc.retryable:self._ensure_transport_retry(tid)
   elif 'context exceeds budget' in str(exc) or 'evidence exceeds 32KB' in str(exc):self._ensure_context_retry(tid)
   status.update(state='WAIT_MODEL_BACKOFF' if exc.retryable else 'WAIT_MODEL_OUTPUT',model_health=health,error_type=exc.code)
  except Exception as exc:
   with self.s.con:
    self.s.con.execute('UPDATE autonomous_research SET finished=?,state=? WHERE id=?',(self.clock(),'BLOCKED_'+type(exc).__name__,rid))
    self.s.event(tid,'autopilot_error',{'kind':type(exc).__name__})
   status.update(state='WAIT_MODEL_OR_EVIDENCE',error_type=type(exc).__name__)
  return self._report(status)
 def _report(self,status):
  from .supervision import follow_up
  status.setdefault('model_health',self._model_health())
  status['continuous_research']=self.config['continuous_research']
  status['research_counts']=self._research_counts()
  status['source_queue']=[dict(r) for r in self.s.con.execute("SELECT a.kind,a.reason,count(*) AS count FROM source_admission a JOIN tasks t ON t.id=a.task WHERE t.state='QUEUED' AND NOT EXISTS (SELECT 1 FROM bridge_task_sources b WHERE b.source=t.id) GROUP BY a.kind,a.reason")]
  status['handoffs']=[dict(r) for r in self.s.con.execute('SELECT task,state,updated FROM simulation_handoffs WHERE target_plan=? ORDER BY updated DESC LIMIT 15',(self.bridge.plan,))]
  status['blocks']=[dict(r) for r in self.s.con.execute('SELECT task,code,reason,next_at FROM bridge_attempts ORDER BY task DESC LIMIT 10')]
  try:
   tracking_status=dict(status,blocks=[dict(r) for r in self.s.con.execute('SELECT task,code,reason,next_at FROM bridge_attempts')])
   tracked=follow_up(self.root,tracking_status,self.clock())
   status['supervision']={k:tracked[k] for k in ('open_count','overdue_count','new_full_results_since_previous_snapshot')}
  except (OSError,ValueError,TypeError) as exc:
   status['supervision']={'state':'FOLLOW_UP_ERROR','error_type':type(exc).__name__}
  save(self.out/'latest.json',status)
  lines=['# AI 研究到模拟自动交接','',f'状态：{status["state"]}；目标队列：{self.bridge.plan}。','仅追加既有回测器队列，不提交、不新增槽位或提高额度。',f'每天最多{self.config["max_daily_research"]}轮研究、最多{self.config["max_daily_jobs"]}个新交接作业；队列拥挤时先等待。','', '## 交接记录','']
  lines+=['[查看总调度卡点、责任与下一动作](../supervision/latest.md)','']
  if self.config['continuous_research']:lines[4]='持续研究模式：不按旧24轮/16作业计数停工；实际回测额度、原槽位、待执行队列容量及错误退避仍生效。'
  for h in status['handoffs']:lines.append(f'- 研究任务 {h["task"]}：{h["state"]}')
  lines+=['','## 待处理原因','']
  for b in status['blocks']:lines.append(f'- 任务 {b["task"]}：{b["code"]}；{b["reason"]}')
  if status.get('evolution'):
   ev=status['evolution'];lines+=['',f'本地学习状态：{ev.get("status")}；覆盖范围组 {ev.get("coverage_groups",0)}、真实受控对照 {ev.get("controlled_pairs",0)}。详见 ../evolution/latest.json；统计不代表可提交。']
  counts=status['research_counts']
  lines+=['',f'今日独立审查完成 {counts["reviewed"]} 轮（通过 {counts["approved"]}、退回 {counts["rejected"]}）；格式失败 {counts["format_failures"]}、技术失败 {counts["transport_failures"]}、旧故障原因未知 {counts["legacy_unknown"]}、研究中 {counts["running"]}。',f'审查退回仅冷却研究来源，不代表经济机制无效；信号放大 {counts["signal_amplification"]} 轮、来源修复 {counts["quality_repair"]} 轮、探索 {counts["exploration"]} 轮。']
  pending_sources=sum(r['count'] for r in status['source_queue'] if r['kind']=='CORRELATION_PENDING')
  lines.append(f'相关性待核来源 {pending_sources} 条：不视为性能失败；有双2差距且有实测信号时优先记信号放大；否则记新机制探索。每第四个已审研究机会优先保留给有真实强信号的待核来源，其余优先明确质量失败修复。')
  lines+=['','APPROVED 仍只是研究审查通过；QUEUED 只表示已交本地队列；COMPLETED/REUSED 表示已拿到或复用真实回测结果。是否可提交以自动候选清单为准。']
  path=self.out/'latest.md';tmp=path.with_suffix('.pending');tmp.write_text('\n'.join(lines)+'\n');tmp.replace(path)
  return status

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--config',type=Path);p.add_argument('--watch',action='store_true');p.add_argument('--no-research',action='store_true');p.add_argument('--task',type=int);a=p.parse_args()
 config_path=a.config or a.root/'30_runs/research_flow/bridge_config.json';config={**DEFAULT,**(read(config_path,{}) or {})}
 out=a.root/'30_runs/research_flow/autopilot';out.mkdir(parents=True,exist_ok=True)
 with (out/'process.lock').open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise SystemExit('autopilot already running')
  with Store(a.root/'30_runs/research_flow/flow.sqlite',a.root) as s:
   coordinator=Coordinator(s,config)
   if a.task:
    result=coordinator._attempt(a.task);print(encode(result));return 0
   while True:
    try:
     fresh=read(config_path,{}) or {}
     for key,maximum in [('max_daily_jobs',16),('max_daily_research',24),('max_pending',12)]:
      if key in fresh and (not isinstance(fresh[key],int) or not 1<=fresh[key]<=maximum):raise ValueError('bridge config outside bounds')
     if 'continuous_research' in fresh and type(fresh['continuous_research']) is not bool:raise ValueError('continuous_research must be boolean')
     coordinator.config.update(fresh)
     coordinator.bridge.config=coordinator.config
     result=coordinator.tick(research=not a.no_research)
     print(encode({k:result.get(k) for k in ('at','state','actions','research_task','research_result')}),flush=True)
    except KeyboardInterrupt:return 130
    except Exception as exc:
     save(out/'error.json',{'at':time.time(),'error_type':type(exc).__name__});print('autopilot error: '+type(exc).__name__,flush=True)
     if not a.watch:return 1
    if not a.watch:return 0
    time.sleep(max(60,int(coordinator.config['interval'])))
if __name__=='__main__':raise SystemExit(main())
