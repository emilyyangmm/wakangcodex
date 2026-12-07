"""Bounded automatic local SC refresh using the existing local_corr tool.
Reads platform PnL only, never launches simulations, platform SC, or submissions.
Keeps its own caches; never overwrites the running workers' state or PnL stores.
"""
from __future__ import annotations
import hashlib,json,time,math,re
from pathlib import Path
from datetime import datetime
if __package__:
 from . import local_corr as LC
else:
 import local_corr as LC

def read(path):
 try:return json.loads(Path(path).read_text())
 except FileNotFoundError:return {}

def write(path,value):
 path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_suffix('.pending');tmp.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False));tmp.replace(path)

def pool_fingerprint(meta,region):
 members={a:m for a,m in meta.get('alphas',{}).items() if a in LC.same_region(meta,region)}
 return hashlib.sha256(json.dumps(members,sort_keys=True,separators=(',',':')).encode()).hexdigest()

class LocalSCRefresh:
 def __init__(self,root,client_provider,clock=time.time,fetch_pool=None,fetch_pnl=None):
  self.root=Path(root);self.out=self.root/'30_runs/delivery_watch/sc';self.out.mkdir(parents=True,exist_ok=True)
  self.client_provider=client_provider;self.clock=clock;self.fetch_pool=fetch_pool;self.fetch_pnl=fetch_pnl or LC.fetch_pnl_once;self._meta=None;self._meta_at=0
 def pool(self):
  shared=read(self.root/'30_runs/_submitted_meta.json')
  if self._meta is None or self.clock()-self._meta_at>300 or shared.get('updated',0)>self._meta.get('updated',0):
   meta=self.fetch_pool() if self.fetch_pool else LC.refresh_submitted(self.client_provider(),max_age=300,force=bool(shared.get('updated',0)>(self._meta or read(self.out/'pool.json')).get('updated',0)),path=self.out/'pool.json')
   if not isinstance(meta,dict) or not isinstance(meta.get('alphas'),dict):raise ValueError('submitted pool incomplete')
   self._meta=meta;self._meta_at=self.clock()
  return self._meta
 def cached(self,aid,region):
  if not re.fullmatch(r'[A-Za-z0-9_-]+',aid):raise ValueError('invalid alpha id')
  data=read(self.out/(aid+'.json'))
  return dict(data,source='cache') if data.get('region')==region else {}
 def calculate(self,aid,region):
  if not re.fullmatch(r'[A-Za-z0-9_-]+',aid):raise ValueError('invalid alpha id')
  now=self.clock();meta=self.pool();fingerprint=pool_fingerprint(meta,region);path=self.out/(aid+'.json')
  old=read(path)
  if old.get('pool_fingerprint')==fingerprint:
   if old.get('status')=='DONE' and 0<=now-old.get('at',0)<21600:return dict(old,source='cache')
   if now<old.get('next_at',0):return old
  pool=[a for a in LC.same_region(meta,region) if a!=aid]
  combined={}
  for name in ['_pnl_cache.json','_pnl_ref_cache.json']:combined.update(read(self.root/'30_runs'/name))
  own=read(self.out/'pnl.json');combined.update(own);downloads=0
  retries=read(self.out/'fetch_backoff.json')
  for item in [*pool,aid]:
   if combined.get(item) is not None:continue
   if now<(retries.get(item) or {}).get('next_at',0):continue
   if downloads>=4:break
   downloads+=1
   status,value=self.fetch_pnl(self.client_provider(),item)
   if status=='ok':combined[item]=value;own[item]=value;retries.pop(item,None)
   else:retries[item]={'status':status,'next_at':now+(max(30,float(value)) if status=='wait' else 600)}
  if downloads:
   write(self.out/'pnl.json',own);write(self.out/'fetch_backoff.json',retries)
  missing=[a for a in pool if combined.get(a) is None]
  result={'alpha':aid,'region':region,'pool_fingerprint':fingerprint,'pool_updated':meta.get('updated'),'at':now,'status':'WAIT_DATA','value':None,'missing':len(missing),'downloads':downloads,'expected':len(pool),'next_at':now+60}
  if not missing and combined.get(aid) is not None:
   store=type('ReadOnlyPnlView',(),{'load':lambda self:combined})()
   scored=LC.local_sc(combined[aid],meta,store,region,exclude=aid)
   incomplete=scored['compared']!=len(pool) or not pool or scored['missing']>0
   result['local']={'compared':scored['compared'],'unfetched':len(missing),'uncomparable':len(pool)-scored['compared'],'top':scored['top'][:8]}
   value=scored.get('max')
   if not incomplete and isinstance(value,(int,float)) and math.isfinite(value):
    result.update(status='DONE',value=value,finished=datetime.fromtimestamp(now).astimezone().isoformat(timespec='seconds'),next_at=now+21600)
   else:result.update(status='WAIT_OVERLAP',next_at=now+1800)
  write(path,result);return dict(result,source='calculated')
