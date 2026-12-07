"""Official theme-field evidence. No inference from region or recommended datasets."""
import json,re,time,fcntl
from datetime import datetime,timezone,timedelta
from pathlib import Path

MAX_AGE=21600
def path_for(root,st):
 if st.get('region')!='HKG' or st.get('universe') not in ('TOP800','TOP500') or st.get('delay')!=1:raise ValueError('unsupported theme scope')
 return Path(root)/'30_runs/theme_catalog'/f"hkg_{st['universe'].lower()}_d1.json"
def load_catalog(root,st):
 try:return json.loads(path_for(root,st).read_text())
 except (OSError,ValueError):return {}
def save_catalog(root,st,data):
 p=path_for(root,st);p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix('.pending');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False));tmp.replace(p)
def active(theme,now):
 day=datetime.fromtimestamp(now,timezone(timedelta(hours=8))).strftime('%Y-%m-%d')
 return bool(theme.get('id') and theme.get('startDate','9999')<=day<=theme.get('endDate','0000'))
def refresh(root,client,st,now):
 old=load_catalog(root,st)
 if active(old.get('theme',{}),now) and 0<=now-old.get('at',0)<MAX_AGE:return old
 response=client.get('https://api.worldquantbrain.com/users/self/themes',retries=0)
 if response.status_code!=200:raise ValueError('theme HTTP '+str(response.status_code))
 data=response.json();rows=data if isinstance(data,list) else data.get('results',[])
 matches=[t for t in rows if isinstance(t,dict) and not t.get('powerPool') and active(t,now) and re.search(r'\bHKG\b',t.get('name','')+' '+t.get('requirements','')) and re.search(r'HKG\s*/\s*D1|Delay[- ]1',t.get('name','')+' '+t.get('requirements',''),re.I)]
 if len(matches)!=1:raise ValueError('no unique active HKG theme')
 theme=matches[0];old_fields=old.get('fields',{}) if old.get('theme',{}).get('id')==theme['id'] else {}
 result={'at':now,'theme':theme,'fields':old_fields,'source':'GET /users/self/themes','scope':st,'limits':'主题和字段资格不是Alpha提交通过；3倍还需单数据集及平台检查确认。'}
 save_catalog(root,st,result);return result
def record_fields(root,st,rows,now,theme_requested=False):
 if not theme_requested:return 0
 p=path_for(root,st);p.parent.mkdir(parents=True,exist_ok=True)
 with p.with_suffix('.lock').open('a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX);d=load_catalog(root,st);theme=d.get('theme') or {}
  if not active(theme,now) or not 0<=now-d.get('at',0)<MAX_AGE:return 0
  fields=d.setdefault('fields',{});added=0
  for row in rows:
   if (row.get('region'),row.get('universe'),row.get('delay'))!=(st.get('region'),st.get('universe'),st.get('delay')):continue
   if row.get('type') not in ('MATRIX','VECTOR') or not row.get('id') or not (row.get('dataset') or {}).get('id'):continue
   if not any(isinstance(t,dict) and t.get('id')==theme['id'] for t in row.get('themes',[])):continue
   news=bool('news' in row['dataset']['id'].lower() or re.search(r'(?:^|_)news(?:_|$)',row['id'],re.I) or re.search(r'\bnews\b',row.get('description',''),re.I))
   fields[row['id']]={'at':now,'dataset':row['dataset']['id'],'type':row['type'],'theme_id':theme['id'],'news_related':news,'source':'GET /data-fields?theme=true','scope':{k:st.get(k) for k in ('region','universe','delay')}};added+=1
  save_catalog(root,st,d);return added
def allows(root,st,fields,now=None):
 now=time.time() if now is None else now;d=load_catalog(root,st);theme=d.get('theme') or {}
 if not active(theme,now) or not 0<=now-d.get('at',0)<MAX_AGE:return False
 return any((e:=d.get('fields',{}).get(f)) and not e.get('news_related') and e.get('theme_id')==theme['id'] and 0<=now-e.get('at',0)<MAX_AGE for f in fields)
