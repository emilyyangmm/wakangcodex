"""Local daily evidence distillation and bounded retrieval, isolated from simulation workers."""
import json,time,hashlib,gzip
from pathlib import Path
from datetime import datetime,timezone,timedelta
from .store import encode
from .memory import Memory
from .learning import Learning

class Evolution:
 def __init__(self,s):
  self.s=s;self.memory=Memory(s);self.learning=Learning(s);self.out=s.root/'30_runs/research_flow/evolution';self.out.mkdir(parents=True,exist_ok=True);self.latest=None;self.persisted_at=None;self.persisted_day=None
 def _backfill(self):
  # Older model rounds retain immutable research.json; register only exact task result matches.
  for task in self.s.tasks():
   if not isinstance(task.get('result'),dict):continue
   proposed=task['result'].get('proposal')
   if not isinstance(proposed,dict) or not proposed.get('variants'):continue
   for eid in task.get('evidence',[]):
    row=self.s.con.execute('SELECT path FROM evidence WHERE id=?',(eid,)).fetchone()
    if not row or Path(row[0]).name!='research.json':continue
    try:self.learning.record_proposal(task['id'],task['result'],eid)
    except (ValueError,KeyError,TypeError,OSError):pass
    break
 def _signature(self):
  def count(table):
   return self.s.con.execute('SELECT count(*) FROM '+table).fetchone()[0] if self.s.con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone() else 0
  def revision(table):
   return self.s.con.execute('SELECT coalesce(max(rowid),0) FROM '+table).fetchone()[0] if count(table) else 0
  return [count('bridge_feedback'),count('learning_proposals'),revision('history_jobs'),revision('history_results')]
 def _load(self):
  row=self.s.con.execute("SELECT value FROM config WHERE key='evolution_latest'").fetchone()
  if row:
   eid=row[0];self.s.check_evidence([eid]);p=Path(self.s.con.execute('SELECT path FROM evidence WHERE id=?',(eid,)).fetchone()[0])
   if p.name.endswith('.json.gz'):
    with gzip.open(p,'rt',encoding='utf-8') as f:self.latest=json.load(f)
   else:self.latest=json.loads(p.read_text())
   self.persisted_at=self.latest['at'];self.persisted_day=self.latest['day'];self.learning._report=self.latest['learning']
 def refresh(self,force=False,now=None):
  now=time.time() if now is None else now
  try:
   if self.latest is None:self._load()
   day=datetime.fromtimestamp(now,timezone(timedelta(hours=8))).strftime('%Y-%m-%d');signature=self._signature();old=self.latest
   failed=old and old['memory'].get('status')!='OK'
   retry_memory=failed and now-old['at']>=300
   if not force and old and old['day']==day and old['signature']==signature and not retry_memory and self.persisted_at is not None and now-self.persisted_at<21600:return self.summary()
   memory_changed=force or retry_memory or not old or old['day']!=day or old['signature'][0]!=signature[0] or old['signature'][2:]!=signature[2:]
   if memory_changed:self._backfill();signature=self._signature()
   memory=self.memory.refresh(now) if memory_changed else old['memory']
   learning=self.learning.refresh(now)
   record={'day':day,'at':now,'signature':signature,'memory':memory,'learning':learning,'claims':'局部实测数值与覆盖统计；不证明经济因果，不改变提交门槛。'}
   # Canonical observations live in SQLite/raw ledgers. Recompute the in-memory
   # view whenever needed, but persist at most one compressed checkpoint per 6h.
   # Old hash-bound evidence is never overwritten or automatically deleted.
   if force or self.persisted_at is None or self.persisted_day!=day or now-self.persisted_at>=21600:
    data=gzip.compress(encode(record).encode(),mtime=0);digest=hashlib.sha256(data).hexdigest();p=self.out/(digest+'.json.gz')
    if not p.exists():p.write_bytes(data)
    eid=self.s.add_evidence(p)
    with self.s.con:self.s.con.execute("INSERT OR REPLACE INTO config VALUES('evolution_latest',?)",(eid,))
    self.persisted_at=now;self.persisted_day=day
   self.latest=record
   self._write_summary()
   return self.summary()
  except Exception as exc:
   return {'status':'WAIT_LOCAL_EVIDENCE','error_type':type(exc).__name__,'previous_available':bool(self.latest)}
 def summary(self):
  if not self.latest:return {'status':'EMPTY'}
  r=self.latest['learning'];return {'status':('READY' if self.latest['memory'].get('status')=='OK' else 'PARTIAL'),'as_of':self.latest['at'],'memory':self.latest['memory'],'coverage_groups':len(r['coverage']),'controlled_pairs':sum(x['controlled'] for x in r['coverage']),'process_rejections':r['process_rejections'],'ignored_sources':r['ignored_sources'],'submittability_established':False}
 def _write_summary(self):
  r=self.summary();p=self.out/'latest.json';t=p.with_suffix('.pending');t.write_text(encode(r));t.replace(p)
  self.memory.write_notebook(self.out/'本系统知识沉淀.md',r.get('memory',{}),self.latest['at'])
 def context(self,dataset,settings,field=None):
  if self.latest is None:self._load()
  if not self.latest:return {},[]
  rows=self.learning.context(dataset,settings,limit=3).get('coverage',[])
  keys=('structure','attempts','valid','technical_missing','unknown_checks','unknown_other_checks','controlled','improved','regressed','unchanged','cool_until','proposals','templates','template_association')
  coverage={'scope':{'dataset':dataset,'region':settings.get('region'),'universe':settings.get('universe'),'delay':settings.get('delay')},'groups':[{k:r.get(k) for k in keys} for r in rows],'limits':'只代表已测结构；未覆盖不是无效。不得把文稿拒绝当经济失败。'}
  facts=[]
  for item in self.memory.retrieve(dataset,settings,limit=3,field=field):
   # Hash-bound references remain intact; oversized facts are skipped, never silently rewritten.
   if len(encode(item).encode())<=1800:facts.append(item)
  return coverage,facts
