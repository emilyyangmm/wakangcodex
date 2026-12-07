"""Bounded historical seed recovery when recent regional signals leave research idle."""
import json
from datetime import datetime,timezone
from .knowledge import _snapshot
from .normalization import expression_fields
from .regional_experience import read
from .store import encode
from tools.signal_strength import assess

def replenish(s,platform,region,plan,now):
 if region!='HKG':return {'state':'SCOPE'}
 path=s.root/'30_runs/research_flow/historical_feed.json';state=read(path,{})
 if now<state.get('next_at',0):return {'state':'BACKOFF','next_at':state['next_at']}
 tried=state.setdefault('tried',{});rows=[];source=s.root/'30_runs/platform_alphas.jsonl'
 def finish(result):
  state.update(next_at=now+300,last=result);path.parent.mkdir(parents=True,exist_ok=True)
  tmp=path.with_suffix('.pending');tmp.write_text(encode(state));tmp.replace(path);return result
 if not source.exists():return finish({'state':'NO_HISTORY'})
 rejected=read(s.root/'30_runs/user_marks/rejections.json',{}).get('items',{})
 marks=read(s.root/'30_runs/user_marks/state.json',{}).get('items',{})
 for line in source.read_text().splitlines():
  try:a=json.loads(line)
  except ValueError:continue
  aid=a.get('id')
  prior=tried.get(aid,{})
  if a.get('region')!=region or a.get('delay')!=1 or not aid or (prior and (prior.get('state')!='WAIT' or prior.get('next_at',0)>now)) or aid in rejected or marks.get(aid,{}).get('color')=='RED':continue
  base=dict(a,alpha=aid,status='OK',expr=a.get('code'),long=a.get('longCount'),short=a.get('shortCount'))
  if not assess(base)['has_signal'] or any(type(base.get(k)) not in (int,float) or base[k]<100 for k in ('long','short')):continue
  try:fields=expression_fields(a.get('code',''))['data_fields']
  except ValueError:continue
  if not 1<=len(fields)<=2:continue
  # Prioritize actual metric near misses before already passing bases awaiting correlation.
  rows.append((a.get('sharpe',0)>=1.58,-a.get('fitness',0),aid,a))
 if not rows:return finish({'state':'NO_UNTRIED_SOURCE'})
 _,_,aid,old=min(rows);attempts=tried.get(aid,{}).get('attempts',0)+1;tried[aid]={'at':now,'state':'VERIFYING','attempts':attempts}
 try:
  detail=platform.detail(aid);st=detail.get('settings') or {};metrics=detail.get('is') or {};code=(detail.get('regular') or {}).get('code')
  proof=_snapshot(s,'historical-live-detail:'+aid,{'at':now,'detail':detail,'historical':old})
  if detail.get('id')!=aid:raise ValueError('alpha identity mismatch')
  if detail.get('color')=='RED' or detail.get('status')!='UNSUBMITTED':
   tried[aid]['state']='EXCLUDED';return finish({'state':'SOURCE_REJECTED','alpha':aid,'evidence':proof})
  required=('region','universe','delay','instrumentType','simulationMode','decay','neutralization','truncation','maxTrade','language')
  if any(st.get(k) is None for k in required) or st['region']!=region or st['delay']!=1 or st['simulationMode']!='FULL' or st['instrumentType']!='EQUITY':raise ValueError('incomplete live settings')
  fields=expression_fields(code)['data_fields']
  if not 1<=len(fields)<=2:raise ValueError('field scope unsupported')
  base=dict(alpha=aid,expr=code,settings=st,mode='FULL',status='OK',checks=metrics.get('checks') or [],color=detail.get('color'),
   sharpe=metrics.get('sharpe'),fitness=metrics.get('fitness'),turnover=metrics.get('turnover'),long=metrics.get('longCount'),short=metrics.get('shortCount'))
  if not assess(base)['has_signal'] or any(type(base.get(k)) not in (int,float) or base[k]<100 for k in ('long','short')):raise ValueError('live source has no verified nonsparse signal')
  metadata={f:platform.field(f,st) for f in fields}
  if any(m.get('id')!=f for f,m in metadata.items()):raise ValueError('field identity mismatch')
  datasets={(m.get('dataset') or {}).get('id') for m in metadata.values()}
  if len(datasets)!=1 or None in datasets:raise ValueError('cross dataset or missing metadata')
  dataset=next(iter(datasets));field=sorted(fields)[0]
  record=dict(dataset=dataset,field=field,settings=st,base=base,metadata=metadata,historical_source=True,live_detail_evidence=proof,
   ts=datetime.fromtimestamp(now,timezone.utc).isoformat(),limits='历史来源重新核对详情，未重新模拟；诊断和审查仍必要，不代表当前SC/PC通过。')
  eid=_snapshot(s,'historical-research-source:'+aid,record)
  task=s.add_task('historical-source:'+plan+':'+aid,'depth',f'{region}/{st["universe"]}/1/{dataset}/{field}',
   dict(dataset=dataset,field=field,settings=st,source_evidence=eid,historical_source=True,bridge_target_plan=plan,
    diagnosis_required=True,purposeful_tuning_v2=True,goal='近期没有有效信号时接续香港历史强信号：保留实际原式与完整设置，先诊断再单轴定向调优；不能降低交付门槛。'))
  tried[aid].update(state='QUEUED',task=task)
  return finish({'state':'QUEUED','alpha':aid,'task':task,'evidence':eid})
 except (ValueError,OSError,KeyError,TypeError) as exc:
  # Preserve evidence, retain a bounded retry for transport/metadata issues, no guessed settings.
  tried[aid].update(state='WAIT',next_at=now+(1800 if attempts<2 else 21600))
  return finish({'state':'WAIT_VERIFIED_SOURCE','alpha':aid,'error_type':type(exc).__name__})
