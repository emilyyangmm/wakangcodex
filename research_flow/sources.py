"""Local evidence classification and cheap source admission; no platform calls."""
from __future__ import annotations
import json,math
from datetime import datetime
from .bridge import fields_of,P

CORRELATION={'PROD_CORRELATION','SELF_CORRELATION','PC','SC','PPC'}

def _correlation(value):
 text=str(value).upper()
 return any(k in text for k in CORRELATION if len(k)>3) or text in CORRELATION

def classify(record):
 """Only the exact baseline alpha's verdict supplies confirmed failure evidence."""
 record=record if isinstance(record,dict) else {}
 base=record.get('base');base=base if isinstance(base,dict) else {};aid=base.get('alpha')
 final=record.get('final');final=final if isinstance(final,dict) else {};verdict=final.get(aid);verdict=verdict if isinstance(verdict,dict) else {}
 failures=verdict.get('fails');failures=failures if isinstance(failures,list) else []
 pending=verdict.get('pending');pending=pending if isinstance(pending,list) else []
 failures=[x for x in failures if isinstance(x,str) and not x.startswith('DELIVERY_') and x not in ('USER_SHARPE_2','USER_FITNESS_2')]
 pending=[x for x in pending if isinstance(x,str) and not x.startswith('DELIVERY_')]
 if not final and isinstance(base.get('checks'),list):
  observed=[c.get('name') for c in base['checks'] if isinstance(c,dict) and c.get('result')=='FAIL' and isinstance(c.get('name'),str)]
  failures=list(dict.fromkeys(failures+observed))
 quality=[x for x in failures if not _correlation(x)]
 settings={**(record.get('settings') if isinstance(record.get('settings'),dict) else {}),**(base.get('settings') if isinstance(base.get('settings'),dict) else {})}
 mode=base.get('mode') or settings.get('simulationMode')
 finite=lambda v:isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
 valid=bool(aid and isinstance(base.get('expr'),str) and mode=='FULL' and base.get('status') in ('OK','REUSED') and finite(base.get('sharpe')) and finite(base.get('fitness')))
 if not valid:kind='TECHNICAL_PENDING'
 elif quality:kind='QUALITY_REPAIR'
 elif pending or failures:
  kind='CORRELATION_PENDING' if all(_correlation(x) for x in [*pending,*failures]) else 'TECHNICAL_PENDING'
 else:kind='EXPLORATION'
 try:at=datetime.fromisoformat(record.get('ts') or '').timestamp()
 except (ValueError,TypeError):at=0
 from tools.signal_strength import assess
 quality_assessment=assess(dict(base,settings=settings))
 return {'user_quality':quality_assessment,'kind':kind,'alpha':aid,'fails':quality if valid else [],'correlation_fails':[x for x in failures if _correlation(x)],'pending':pending,'at':at,'strong':bool(valid and base['sharpe']>=1.2 and base['fitness']>=.8),'baseline':base.get('expr')}

def read_source(store,task):
 eid=task['payload'].get('source_evidence')
 if not eid:return {},'WAIT_SOURCE_EVIDENCE'
 try:
  store.check_evidence([eid])
  row=store.con.execute('SELECT path FROM evidence WHERE id=?',(eid,)).fetchone()
  from pathlib import Path
  raw=json.loads(Path(row[0]).read_text())
  if isinstance(raw,dict):raw=raw.get('record',raw)
  if not isinstance(raw,dict):return {},'WAIT_SOURCE_EVIDENCE'
  return raw,None
 except (ValueError,OSError,TypeError):return {},'WAIT_SOURCE_EVIDENCE'

def local_admission(task,record,settings,state,blacklist):
 """Reject locally evident execution problems without silently changing the baseline."""
 p=task['payload'];ai=state.get('ai') or {};field=p.get('field');dataset=p.get('dataset')
 if dataset=='model110' or dataset in ai.get('skip_datasets',{}):return 'EXCLUDED_DATASET'
 if settings.get('region') not in ('USA','HKG') or any(settings.get(k)!=v for k,v in [('delay',1),('instrumentType','EQUITY')]):return 'SCOPE'
 if not field or field in blacklist or field in ai.get('exclude_fields',{}):return 'EXCLUDED_OR_MISSING_FIELD'
 from tools.anomaly_audit import classify as activity
 audit=activity(record.get('base') or {})
 if audit['state']!='CLEAR':return 'ANOMALY_'+audit['state']
 info=classify(record)
 if info['kind']=='TECHNICAL_PENDING':return 'WAIT_SOURCE_FULL_EVIDENCE'
 try:referenced=fields_of(info['baseline'])
 except (ValueError,TypeError):return 'BASELINE_EXPRESSION'
 if field not in referenced:return 'BASELINE_MAIN_FIELD'
 if referenced & (blacklist|set(ai.get('exclude_fields',{}))):return 'EXCLUDED_BASELINE_FIELD'
 from .normalization import auxiliary_group_dependencies
 actual=referenced-P.SUPPORT_FIELDS-auxiliary_group_dependencies(info['baseline'])
 # A declared extra identifier alone is not evidence that it belongs to this dataset.
 metadata=record.get('metadata') or {}
 known={field}
 if isinstance(metadata,dict):
  for name,m in metadata.items():
   if not isinstance(m,dict):continue
   ds=m.get('dataset');ds=ds.get('id') if isinstance(ds,dict) else ds
   if m.get('id')==name and ds==dataset:known.add(name)
 if actual-known:return 'BASELINE_UNDECLARED_OR_CROSS_DATASET'
 if not 1<=len(actual)<=2:return 'BASELINE_FIELD_LIMIT'
 return None
