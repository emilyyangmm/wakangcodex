"""Candidate activity evidence. No score alone proves a whole field unusable."""
import json, math
from datetime import date
from pathlib import Path


def number(value):
 try:return float(value) if not isinstance(value,bool) and math.isfinite(float(value)) else None
 except (ValueError,TypeError,OverflowError):return None


def classify(row):
 row=row or {};proof=row.get('anomaly_audit') or {}
 if proof.get('state')=='ANOMALY':return {'state':'ANOMALY','reason':proof.get('reason','已确认异常')}
 reasons=[]
 if abs(number(row.get('sharpe')) or 0)>5 or abs(number(row.get('fitness')) or 0)>4:reasons.append('高指标需核验有效尾段')
 checks=row.get('checks') or {}
 if isinstance(checks,list):checks={c.get('name'):[c.get('result'),c.get('value')] for c in checks if isinstance(c,dict)}
 value=checks.get('LOW_2Y_SHARPE') or []
 if len(value)>1 and number(value[1])==0:reasons.append('近两年Sharpe为0需核验活动')
 pts=[]
 for item in row.get('yearly') or []:
  if isinstance(item,(list,tuple)) and len(item)>=2 and number(item[0]) is not None and number(item[1]) is not None:pts.append((int(item[0]),float(item[1])))
 if len(pts)>=2 and all(v==0 for _,v in sorted(pts)[-2:]):reasons.append('末两年Sharpe均为0需核验活动')
 if proof.get('state')=='ACTIVE':return {'state':'CLEAR','reason':'实际PnL尾段已核验；不代替其他门禁'}
 return {'state':'REVIEW' if reasons else 'CLEAR','reason':'；'.join(reasons)}


def inspect_pnl(series,end_date):
 """PnL is cumulative: detect trailing flatness by differences, not absolute zero."""
 def review(reason):return {'state':'REVIEW','reason':reason}
 try:
  points=sorted((date.fromisoformat(str(k)[:10]),number(v)) for k,v in (series or {}).items())
  end=date.fromisoformat(str(end_date)[:10])
 except (ValueError,TypeError):return review('PnL日期/模拟终点缺失')
 if len(points)<121 or any(v is None for _,v in points):return review('PnL有效样本不足')
 if not 0<=(end-points[-1][0]).days<=14:return review('PnL未覆盖模拟终点')
 tail=points[-61:]
 if (tail[-1][0]-tail[0][0]).days<60 or any(not 0<(b[0]-a[0]).days<=10 for a,b in zip(tail,tail[1:])):return review('PnL尾段日期覆盖不足')
 flat=all(b[1]==a[1] for a,b in zip(tail,tail[1:]))
 state='ANOMALY' if flat else 'ACTIVE'
 return {'state':state,'reason':'末60个观测收益全0，候选尾段失活' if flat else '末60个观测存在实际收益变化',
         'observations':len(points),'tail_start':tail[0][0].isoformat(),'tail_end':tail[-1][0].isoformat(),'flat_intervals':60 if flat else None}


def read(root):
 try:return json.loads((Path(root)/'30_runs/anomaly_audit/latest.json').read_text())
 except (OSError,ValueError):return {'items':{}}


def evidence(root,row):
 hit=read(root).get('items',{}).get(row.get('alpha'),{})
 return hit if row.get('jobkey') and hit.get('jobkey')==row['jobkey'] else None


def attach(root,row):
 row=dict(row)
 if not row.get('jobkey') and row.get('expr') and row.get('settings'):
  from tools.jobkey import job_key
  try:row['jobkey']=job_key(row['expr'],row['settings'])
  except (TypeError,ValueError):pass
 return dict(row,anomaly_audit=evidence(root,row))


def refresh(root,plans,platform,now,max_requests=1):
 """At most one activity GET per tick, bounded retry; never runs simulations."""
 root=Path(root);data=read(root);items=data.setdefault('items',{});candidates={}
 for plan in plans:
  path=root/f'30_runs/wave_sm_{plan}/results.jsonl'
  if not path.exists():continue
  jobs={}
  try:
   for line in (path.parent/'jobs.jsonl').read_text().splitlines():
    try:j=json.loads(line);jobs[j.get('job')]=j
    except ValueError:continue
   for line in path.read_text().splitlines():
    try:r=json.loads(line)
    except ValueError:continue
    if r.get('status')!='OK' or not r.get('alpha') or not r.get('jobkey'):continue
    j=jobs.get(r.get('job')) or {}
    if j.get('jobkey')!=r['jobkey'] or j.get('settings',{}).get('simulationMode')!='FULL':continue
    if classify(r)['state']!='REVIEW':continue
    old=items.get(r['alpha'],{})
    if old.get('jobkey')==r['jobkey'] and (old.get('state') in ('ANOMALY','ACTIVE') or old.get('next_at',0)>now):continue
    candidates[r['alpha']]=(r,j)
  except OSError:continue
 requests=0
 for aid,(r,j) in sorted(candidates.items(),key=lambda kv:kv[1][0].get('ts',''),reverse=True):
  if requests>=max_requests:break
  old=items.get(aid,{})
  # Exhausted failures remain pending and move aside; no endless polling.
  tries=old.get('tries',0)+1
  requests+=1
  try:
   payload=platform.get('/alphas/'+aid+'/recordsets/pnl')
   props=[p.get('name') for p in (payload.get('schema') or {}).get('properties',[])]
   series={}
   if 'date' in props and 'pnl' in props:
    di,pi=props.index('date'),props.index('pnl')
    series={str(v[di])[:10]:v[pi] for v in payload.get('records',[]) if len(v)>max(di,pi)}
   result=inspect_pnl(series,j.get('settings',{}).get('endDate'))
  except Exception as exc:result={'state':'REVIEW','reason':'活动数据待补','error_type':type(exc).__name__}
  items[aid]=dict(result,jobkey=r['jobkey'],at=now,tries=tries,next_at=now+(21600 if tries>=3 else 300),source='GET /alphas/{id}/recordsets/pnl')
 path=root/'30_runs/anomaly_audit/latest.json';path.parent.mkdir(parents=True,exist_ok=True)
 tmp=path.with_suffix('.pending');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False));tmp.replace(path)
 return {'requests':requests,'review':sum(v.get('state')=='REVIEW' for v in items.values()),'confirmed':sum(v.get('state')=='ANOMALY' for v in items.values())}
