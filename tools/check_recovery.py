"""Bounded real submission-check polling. Never submits or writes simulation workers."""
import json,math
from pathlib import Path
from datetime import datetime

def finite_json(value):
 if isinstance(value,float) and not math.isfinite(value):return None
 if isinstance(value,dict):return {k:finite_json(v) for k,v in value.items()}
 if isinstance(value,list):return [finite_json(v) for v in value]
 return value

class CheckRecovery:
 def __init__(self,root,request,clock):
  self.path=Path(root)/'30_runs/delivery_watch/recovery.json';self.request=request;self.clock=clock
  self.data=json.loads(self.path.read_text()) if self.path.exists() else {};self.remaining=0
  self.backoff_path=self.path.with_name('check_http_backoff.json')
  self.http_backoff=json.loads(self.backoff_path.read_text()).get('until',0) if self.backoff_path.exists() else 0
 def begin(self,budget=2):self.remaining=budget
 def save(self):
  self.path.parent.mkdir(parents=True,exist_ok=True);tmp=self.path.with_suffix('.pending');tmp.write_text(json.dumps(self.data,ensure_ascii=False,allow_nan=False));tmp.replace(self.path)
 def check(self,kind,aid):
  now=self.clock();key=kind+':'+aid;c=self.data.get(key,{})
  if c.get('done') and 0<=now-c.get('at',0)<21600:return c
  # A passive result-read is not a completed real /check; migrate only unknown legacy attempts.
  if kind=='pc' and not c.get('done') and c.get('protocol')!='submission-check-v1':c={}
  active={k for k,x in self.data.items() if k.startswith('pc:') and not x.get('done') and x.get('protocol')=='submission-check-v1' and x.get('status')=='RUNNING' and now-x.get('at',0)<2700}
  if kind=='pc' and key not in active and len(active)>=2:return dict(c,done=False,value=None,status='WAIT_PC_CAPACITY')
  if now<c.get('next_at',0) or now<self.http_backoff or self.remaining<=0:return c
  self.remaining-=1
  attempts=c.get('attempts',0) if now<c.get('cycle_until',0) else 0
  attempts+=1;c={'alpha':aid,'protocol':'submission-check-v1' if kind=='pc' else 'yearly-v1','done':False,'value':None,'at':now,'attempts':attempts,'cycle_until':c.get('cycle_until',now+2700) if attempts>1 else now+2700,'status':'UNKNOWN'}
  try:
   suffix='check' if kind=='pc' else 'recordsets/yearly-stats';c['endpoint']=suffix
   response=self.request('https://api.worldquantbrain.com/alphas/'+aid+'/'+suffix)
   retry=float(response.headers.get('Retry-After') or 0);c['http']=response.status_code
   if response.status_code==429:
    c['status']='THROTTLED';self.http_backoff=now+max(60,retry)
    tmp=self.backoff_path.with_suffix('.pending');tmp.parent.mkdir(parents=True,exist_ok=True);tmp.write_text(json.dumps({'until':self.http_backoff}));tmp.replace(self.backoff_path)
   elif response.status_code==200 and (retry or not (response.text or '').strip()):c['status']='RUNNING'
   elif response.status_code==200 and (response.text or '').strip():
    payload=finite_json(response.json());value=None
    if kind=='pc':
     items=((payload.get('is') or {}).get('checks') or payload.get('checks') or [])
     pc=next((x for x in items if isinstance(x,dict) and x.get('name')=='PROD_CORRELATION'),{})
     value=pc.get('value');result=pc.get('result')
     c['platform_result']=result;c['checks']=items
     directory=self.path.parent/'check_evidence';directory.mkdir(parents=True,exist_ok=True)
     proof=directory/(aid+'-'+str(int(now))+'.json');proof.write_text(json.dumps({'alpha':aid,'at':now,'endpoint':c['endpoint'],'payload':payload},ensure_ascii=False,allow_nan=False));c['evidence']=str(proof)
     if result=='ERROR':c['status']='PLATFORM_ERROR'
     if result=='PENDING':c['status']='RUNNING'
     if type(value) not in (int,float) or not math.isfinite(value) or not -1<=value<=1 or result not in ('PASS','FAIL'):value=None
     if value is not None:
      c.update(platform_result=result,checks=items)
      directory=self.path.parent/'check_evidence';directory.mkdir(parents=True,exist_ok=True)
      proof=directory/(aid+'-'+str(int(now))+'.json');proof.write_text(json.dumps({'alpha':aid,'at':now,'endpoint':c['endpoint'],'payload':payload},ensure_ascii=False,allow_nan=False));c['evidence']=str(proof)
    else:
     props=[p.get('name') for p in (payload.get('schema') or {}).get('properties',[])];yi=props.index('year');si=props.index('sharpe')
     value=[[r[yi],r[si]] for r in payload.get('records',[]) if len(r)>max(yi,si)] or None
    if value is not None:c.update(done=True,value=value,status='DONE',finished=datetime.fromtimestamp(now).astimezone().isoformat(timespec='seconds'))
   delay=max(300 if c['status']=='PLATFORM_ERROR' else 60,retry,min(900,60*2**min(attempts-1,4)))
  except Exception as exc:delay=min(900,60*2**min(attempts-1,4));c['error_type']=type(exc).__name__
  c['next_at']=now+(21600 if c['done'] or attempts>=12 or now>=c['cycle_until'] else delay)
  if not c['done'] and (attempts>=12 or now>=c['cycle_until']):c['cycle_until']=c['next_at']
  self.data[key]=c;self.save();return c
