"""Retrieve old regional observations without pretending they are current gates or controls."""
import json,math,re
from pathlib import Path
from .knowledge import _snapshot
from .store import encode

def read(path,default):
 try:return json.loads(Path(path).read_text())
 except (OSError,ValueError):return default

def finite(x):return type(x) in (int,float) and math.isfinite(x)

def retrieve(s,field,settings,max_bytes=2400):
 region=settings.get('region');delay=settings.get('delay');directory=s.root/'30_runs'
 entries={};sources={};full=set();submitted=set();unknown_delay=set()
 raw=[];p=directory/'platform_alphas.jsonl'
 if p.exists():
  with p.open() as f:
   for line in f:
    try:a=json.loads(line)
    except ValueError:continue
    if isinstance(a,dict):raw.append((p,a,False))
 p=directory/'submitted_alphas.json';doc=read(p,[])
 if isinstance(doc,list):raw.extend((p,a,True) for a in doc if isinstance(a,dict))
 # The recent official snapshot may contain additional/full submitted settings.
 p=s.root/'tracking/official_simulation_options/submitted_recent.json'
 raw.extend((p,a,True) for a in read(p,{}).get('results',[]) if isinstance(a,dict) and a.get('status')=='ACTIVE')
 marks=read(directory/'user_marks/state.json',{}).get('items',{})
 excluded=read(directory/'user_marks/rejections.json',{}).get('items',{})
 for path,a,is_submitted in raw:
  st=a.get('settings') or {};aid=a.get('id')
  if not aid or st.get('region',a.get('region'))!=region:continue
  actual_delay=st.get('delay',a.get('delay'))
  if actual_delay is not None and actual_delay!=delay:continue
  if actual_delay is None:unknown_delay.add(aid)
  code=(a.get('regular') or {}).get('code') or a.get('code')
  if not isinstance(code,str) or not code.strip():continue
  metrics=a.get('is') or a;checks=metrics.get('checks') or []
  if not isinstance(checks,list):checks=[]
  full_mode=st.get('simulationMode',a.get('mode'))=='FULL'
  if full_mode:full.add(aid)
  if is_submitted:submitted.add(aid)
  normalized={k:st.get(k,a.get(k)) for k in ('universe','delay','decay','truncation','maxTrade','maxPosition','nanHandling')}
  normalized['neutralization']=st.get('neutralization',a.get('neut'))
  same=bool(field and re.search(r'\b'+re.escape(field)+r'\b',code))
  color=(marks.get(aid) or {}).get('color',a.get('color'))
  item={'alpha':aid,'settings':normalized,'metrics':{k:metrics.get(k) if finite(metrics.get(k)) else None for k in ('sharpe','fitness','turnover')},
   'same_field':same,'expression':code,'historical_full':full_mode,'historical_submitted':is_submitted,
   'original_excluded':color=='RED' or aid in excluded,
   'historical_fails':[c.get('name') for c in checks if isinstance(c,dict) and c.get('result')=='FAIL'],
   'kind':'REGIONAL_HISTORICAL_OBSERVATION_NOT_CONTROL_OR_CURRENT_PASS'}
  # Prefer the richer FULL observation; retain submission membership independently.
  if aid not in entries or full_mode and not entries[aid]['historical_full']:
   entries[aid]=item;sources[aid]=(path,a)
 for aid in submitted:
  if aid in entries:entries[aid]['historical_submitted']=True
 ordered=sorted(entries.values(),key=lambda x:(not x['same_field'],not x['historical_submitted'],x['settings']['universe']!=settings.get('universe'),-(x['metrics'].get('fitness') or 0),x['alpha']))
 # Avoid filling every slot with submitted winners: include an actual FULL observation
 # and a failure when available, rather than teaching only surviving strategies.
 selected=ordered[:1]
 for predicate in (lambda x:x['historical_full'],lambda x:bool(x['historical_fails'])):
  if not any(predicate(x) for x in selected):
   other=next((x for x in ordered if predicate(x) and x not in selected),None)
   if other:selected.append(other)
 ordered=selected+[x for x in ordered if x not in selected]
 result={'region':region,'counts':{'unique':len(entries),'full':len(full),'historical_submitted':len(submitted),'unknown_delay':len(unknown_delay)},
  'examples':[],'current_submittability_established':False,
  'limits':'历史成绩不是当前门禁；缺失设置保持未知，不作单参数因果对照。已提交低指标不降低用户底线，红色仅作失败经验。'}
 for item in ordered:
  if len(result['examples'])>=3:break
  path,raw=sources[item['alpha']]
  item=dict(item,evidence=_snapshot(s,'regional-history:'+region+':'+item['alpha'],{'source':str(path),'record':raw}))
  candidate=dict(result,examples=result['examples']+[item])
  if len(encode(candidate).encode())<=max_bytes:result['examples'].append(item)
 return result
