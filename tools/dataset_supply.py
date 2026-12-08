"""HKG category-balanced live dataset discovery; no simulation or submission here."""
import json,math,re,sqlite3
from pathlib import Path
from datetime import datetime

def primary_signal_field(name):
 """Raw security identifiers are not numeric seeds; auxiliary use is separate."""
 return bool(name and name!='insd5_nm_kor' and not re.search(r'(?:^|_)(?:ticker|isin|cusip|sedol|company_name|security_name|currency_code|timestamp)(?:_(?:[0-9]+[a-z]*|ii|iii))?$',name,re.I))

def selection_key(field):
 created=field.get('created')
 try:stamp=datetime.fromisoformat(created.replace('Z','+00:00')).timestamp()
 except (TypeError,ValueError,AttributeError,OverflowError):stamp=0
 users=field.get('users');users=users if type(users) is int and users>=0 else float('inf')
 count=field.get('alphas');sweet=type(count) is int and 1<=count<=20 and field.get('coverage',0)>=.9
 return (not sweet,stamp==0,-stamp,users,count if type(count) is int else float('inf'),not bool(field.get('arc_partner_regions')),-field.get('coverage',0),field.get('field',''))

def partner_regions(root,field,dataset,ftype):
 """Exact field/dataset/type intersection is a historical hint, never live ARC proof."""
 try:
  db=sqlite3.connect('file:'+str(Path(root)/'foundation/fields.sqlite')+'?mode=ro',uri=True)
  try:return sorted({r[0] for r in db.execute("SELECT region FROM fields WHERE field=? AND ds=? AND type=? AND region!='HKG' AND cov>=.5",(field,dataset,ftype))})
  finally:db.close()
 except sqlite3.Error:return []

class DatasetSupply:
 def __init__(self,root,client,clock):
  self.root=Path(root);self.client=client;self.clock=clock
  self.path=self.root/'30_runs/dataset_supply/hkg_top800_d1.json'
  try:self.data=json.loads(self.path.read_text())
  except FileNotFoundError:self.data={'datasets':{}}
 def save(self):
  self.path.parent.mkdir(parents=True,exist_ok=True);tmp=self.path.with_suffix('.pending');tmp.write_text(json.dumps(self.data,ensure_ascii=False,indent=2,allow_nan=False));tmp.replace(self.path)
 def ack(self,ds):
  entry=self.data['datasets'][ds]
  entry.update(status='LIVE_PREPARED',prepared_at=self.clock(),prepared_batches=entry.get('prepared_batches',0)+1,next_at=self.clock()+90)
  self.data.pop('pending',None);self.save()
 def tick(self,plan,state,settings):
  if not (plan.get('coverage_campaign') or {}).get('enabled'):return {'status':'DISABLED'}
  if (settings.get('region'),settings.get('universe'),settings.get('delay'),settings.get('instrumentType'))!=('HKG','TOP800',1,'EQUITY'):return {'status':'SCOPE'}
  campaign=(plan.get('coverage_campaign') or {}).get('id')
  if campaign and self.data.get('campaign_id')!=campaign:
   if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',campaign):raise ValueError('invalid campaign id')
   self.path=self.root/'30_runs/dataset_supply'/('hkg_top800_d1-'+campaign+'.json')
   try:self.data=json.loads(self.path.read_text())
   except FileNotFoundError:self.data={'datasets':{},'campaign_id':campaign}
  now=self.clock();ai=state.get('ai') or {};skip=set(ai.get('skip_datasets',{}))|set(plan.get('user_avoid_datasets',[]))|{'model110'}
  if now<self.data.get('next_at',0):return {'status':'BACKOFF'}
  if len(ai.get('priority',[]))>=8:return {'status':'WAIT_EXISTING_PRIORITY'}
  theme_required=bool(plan.get('theme_required'));theme_id=None
  if theme_required:
   from tools.theme_catalog import refresh
   theme_id=refresh(self.root,self.client,settings,now)['theme']['id']
  pending=self.data.get('pending')
  if pending:
   if pending['dataset'] not in skip and (not theme_required or pending.get('theme_id')==theme_id):return dict(pending,status='READY')
   self.data.pop('pending')
  db=sqlite3.connect('file:'+str(self.root/'foundation/fields.sqlite')+'?mode=ro',uri=True)
  try:catalog={ds:cat for ds,cat in db.execute("select distinct ds,cat from fields where region='HKG' and type in ('MATRIX','VECTOR')") if ds and ds not in skip and cat!='news' and not ds.lower().startswith('news')}
  finally:db.close()
  if plan.get('allowed_categories'):catalog={ds:cat for ds,cat in catalog.items() if cat in plan['allowed_categories']}
  # Existing planned coverage is retained. First pass discovers unrepresented datasets.
  planned={f.get('dataset') for f in plan.get('fields',[])}
  prepared={ds for ds,v in self.data['datasets'].items() if v.get('status')=='LIVE_PREPARED'}|planned
  if theme_required:
   # Historical non-theme preparation cannot certify today's theme pool.
   prepared={ds for ds,v in self.data['datasets'].items() if v.get('status')=='LIVE_PREPARED' and v.get('theme_id')==theme_id}
  category_counts={cat:sum(catalog.get(ds)==cat for ds in prepared) for cat in set(catalog.values())}
  breadth=bool(plan.get('breadth_mode'))
  eligible=[ds for ds in catalog if (breadth or ds not in prepared) and (self.data['datasets'].get(ds,{}).get('next_at',0)<=now or (theme_required and self.data['datasets'].get(ds,{}).get('theme_id')!=theme_id))]
  self.data.update(at=now,eligible_catalog_datasets=len(catalog),represented_datasets=len(set(catalog)&prepared),
   limits='represented仅指已准备字段；有效测试与收益信号须查真实回测记录，旧目录不是实时权限证明。')
  if not eligible:
   self.data['next_at']=now+300;self.save();return {'status':'WAIT_UNCOVERED_DATASET'}
  ds=min(eligible,key=lambda ds:((self.data['datasets'].get(ds,{}).get('prepared_batches',int(ds in prepared)) if breadth else 0),category_counts[catalog[ds]],self.data['datasets'].get(ds,{}).get('at',0),ds))
  prior=self.data['datasets'].get(ds,{})
  seen={f.get('field') for f in plan.get('fields',[]) if f.get('dataset')==ds} if breadth else set()
  if breadth:seen|={f.get('field') for f in [*state.get('families',{}).values(),*state.get('closed',{}).values()] if f.get('dataset')==ds}
  offsets=dict(prior.get('offsets') or {});more=False
  rows=[];tier='SWEET_COUNT_COVERAGE'
  for sweet in (True,False):
   page='sweet' if sweet else 'explore';offset=offsets.get(page,0) if breadth else 0
   params=dict(instrumentType='EQUITY',region='HKG',universe='TOP800',delay=1,limit=50,offset=offset);params['dataset.id']=ds
   if theme_required:params['theme']='true'
   if sweet:params.update({'alphaCount>':0,'alphaCount<':21,'coverage>':.9})
   response=self.client.get('https://api.worldquantbrain.com/data-fields',params=params,retries=0)
   if response.status_code!=200:
    retry=max(120,float(response.headers.get('Retry-After') or 0)) if response.status_code==429 else 300
    self.data['next_at']=now+retry;self.data['datasets'][ds]={'status':'HTTP_'+str(response.status_code),'at':now,'next_at':now+retry,'theme_id':theme_id};self.save();return {'status':'HTTP_'+str(response.status_code),'dataset':ds}
   payload=response.json();candidates=payload.get('results')
   if not isinstance(candidates,list):raise ValueError('invalid live field page')
   if theme_required:
    from tools.theme_catalog import record_fields,allows
    record_fields(self.root,settings,candidates,now,theme_requested=True)
   for f in candidates:
    name=f.get('id','');cov=f.get('coverage');count=f.get('alphaCount')
    if name in seen:continue
    if theme_required and not allows(self.root,settings,[name],now):continue
    if re.search(r'(?:^|_)news(?:_|$)',name,re.I) or re.search(r'\bnews\b',f.get('description',''),re.I):continue
    if not primary_signal_field(name) or re.search(r'timestamp|identifier|currency_code|(?:^|_)date(?:_|$)',name,re.I) or name in ai.get('exclude_fields',{}):continue
    if (f.get('dataset') or {}).get('id')!=ds or f.get('type') not in ('MATRIX','VECTOR'):continue
    if (f.get('region'),f.get('universe'),f.get('delay'))!=('HKG','TOP800',1):continue
    if type(cov) not in (int,float) or not math.isfinite(cov) or not .5<=cov<=1 or type(count) is not int or count<0:continue
    if sweet and not (1<=count<=20 and cov>=.9):continue
    rows.append(dict(field=name,dataset=ds,type=f['type'],alphas=count,coverage=cov,users=f.get('userCount'),created=f.get('dateCreated'),category=catalog[ds],source='hkg_dataset_coverage',live_verified_at=now,
     arc_partner_regions=partner_regions(self.root,name,ds,f['type']),arc_intersection_status='LOCAL_CATALOG_HINT_ONLY',selection_policy='SWEET_NEW_BLUE_ARC_V1'))
   if breadth and not rows:
    total=payload.get('count');has_more=type(total) is int and offset+50<total
    offsets[page]=offset+50 if has_more else 0;more=more or has_more
   if rows:break
   tier='LIMITED_EXPLORATION'
  rows=sorted(rows,key=selection_key)[:2]
  self.data['datasets'][ds]={**prior,'status':'READY' if rows else 'PAGE_CONTINUE' if more else 'NO_VALID_FIELDS_ON_PAGES','at':now,'next_at':now+(90 if breadth and more else 21600),'category':catalog[ds],'tier':tier,'theme_id':theme_id,'offsets':offsets,'prepared_batches':prior.get('prepared_batches',int(ds in prepared))}
  self.data['next_at']=now+90
  proof=self.path.parent/(ds+'-'+str(int(now))+'.json');proof.parent.mkdir(parents=True,exist_ok=True);proof.write_text(json.dumps({'at':now,'dataset':ds,'tier':tier,'fields':rows,'scope':settings},ensure_ascii=False,indent=2))
  if rows:self.data['pending']={'dataset':ds,'fields':rows,'tier':tier,'evidence':str(proof),'theme_id':theme_id}
  self.save();return dict(self.data.get('pending') or {'dataset':ds},status='READY' if rows else 'NO_VALID_FIELDS_ON_PAGES')
