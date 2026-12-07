"""Read-only mirror of user's platform colors; never changes an Alpha's color."""
import json
from .store import encode
from .knowledge import _snapshot
COLORS=('BLUE','PURPLE','RED')

class UserMarks:
 def __init__(self,s):
  self.s=s;self.path=s.root/'30_runs/user_marks/state.json';self.path.parent.mkdir(parents=True,exist_ok=True)
  try:self.data=json.loads(self.path.read_text())
  except FileNotFoundError:self.data={'items':{},'scan':0,'offset':0,'seen':[],'next_at':0}
  try:self.delivery_cache=json.loads((self.s.root/'30_runs/delivery_watch/live_cache.json').read_text())
  except FileNotFoundError:self.delivery_cache={}
 def save(self):
  tmp=self.path.with_suffix('.pending');tmp.write_text(encode(self.data));tmp.replace(self.path)
 def observe(self,detail,now,persist=True):
  aid=detail.get('id')
  if not aid:return
  # Snapshot only research-relevant fields, not the account response envelope.
  actual={k:detail.get(k) for k in ('id','color','status','settings','regular','is')}
  eid=_snapshot(self.s,'platform:user-color:'+aid,{'observed_at':now,'detail':actual})
  self.data['items'][aid]={'color':detail.get('color'),'at':now,'evidence':eid,'detail':actual}
  if persist:self.save()
 def lookup(self,aid,now):
  row=self.data['items'].get(aid)
  cached=self.delivery_cache.get(aid,{})
  if cached.get('detail') and (row is None or cached.get('at',0)>row['at']):
   row={'color':cached['detail'].get('color'),'at':cached['at'],'detail':cached['detail'],'evidence':None}
  try:rejected=json.loads((self.path.parent/'rejections.json').read_text()).get('items',{}).get(aid)
  except FileNotFoundError:rejected=None
  if rejected:return {'color':row.get('color') if row else None,'excluded':True,'priority':False,'user_rejection':rejected}
  if not row:return {}
  color=row['color'];fresh=0<=now-row['at']<=86400
  return {'color':color,'observed_at':row['at'],'source_evidence':row.get('evidence'),
          'excluded':color=='RED','priority':fresh and color in ('BLUE','PURPLE'),
          'focus':'TURNOVER' if color=='PURPLE' else 'METRICS' if color=='BLUE' else None,
          'turnover_target':[.15,.30] if color=='PURPLE' else None}
 def refresh(self,platform,now):
  if now<self.data.get('next_at',0):return {'status':'CACHED','count':len(self.data['items'])}
  if not hasattr(platform,'get'):return {'status':'NO_CONNECTOR'}
  color=COLORS[self.data['scan']%3];offset=self.data['offset']
  try:
   response=platform.get('/users/self/alphas',{'status':'UNSUBMITTED','color':color,'limit':100,'offset':offset,'order':'-dateCreated'})
   rows=response.get('results');count=response.get('count')
   if not isinstance(rows,list) or type(count) is not int or any(not r.get('id') or r.get('color')!=color or r.get('status')!='UNSUBMITTED' for r in rows):raise ValueError('unverified color filter')
   if offset==0:self.data['seen']=[]
   for row in rows:self.observe(row,now,persist=False);self.data['seen'].append(row['id'])
   end=offset+len(rows)
   if end>=count:
    seen=set(self.data['seen'])
    # A completed scan clears old labels locally only; no platform mutation.
    for aid,item in self.data['items'].items():
     if item['color']==color and aid not in seen:item['color']=None;item['at']=now
    self.data.update(scan=(self.data['scan']+1)%3,offset=0,seen=[])
   elif not rows:raise ValueError('incomplete empty color page')
   else:self.data['offset']=end
   self.data['next_at']=now+60;self.save()
   return {'status':'SYNCED','color':color,'page_rows':len(rows),'total':count,'count':len(self.data['items'])}
  except (ValueError,OSError,KeyError,TypeError) as exc:
   self.data['next_at']=now+300;self.save();return {'status':'WAIT_MARKS','error_type':type(exc).__name__}
 def ingest(self):
  """Import verified FULL marked seeds within the existing bridge's supported scope.
  Unsupported shapes stay visible, never rewritten to disguise their baseline.
  """
  from .knowledge import Knowledge
  from .normalization import expression_fields
  from .bridge import fields_of
  from datetime import datetime,timezone,timedelta
  k=Knowledge(self.s.root);counts={'queued':0,'retained':0,'unsupported':0}
  for aid,item in self.data['items'].items():
   if item['color'] not in ('BLUE','PURPLE'):continue
   if self.lookup(aid,item['at']).get('excluded'):
    item['research_admission']='USER_REJECTED_ORIGINAL';continue
   detail=item.get('detail') or {};settings=detail.get('settings') or {};metrics=detail.get('is') or {};expr=(detail.get('regular') or {}).get('code') or ''
   reason=None
   if not all(settings.get(key)==value for key,value in [('simulationMode','FULL'),('region','USA'),('universe','TOP3000'),('delay',1)]):reason='WAIT_SUPPORTED_SCOPE'
   try:fields=sorted(expression_fields(expr)['data_fields']);fields_of(expr)
   except ValueError:reason='WAIT_SCRIPT_BASELINE';fields=[]
   metadata={}
   if reason is None:
    if not 1<=len(fields)<=2:reason='WAIT_FIELD_SCOPE'
    else:
     for f in fields:
      rows=[r for r in k.fields(f,region='USA',limit=100) if r['field']==f]
      if len(rows)!=1:reason='WAIT_FIELD_METADATA';break
      m=rows[0];metadata[f]={'id':f,'dataset':{'id':m['dataset']},'type':m['type'],'description':m.get('description')}
     datasets={m['dataset']['id'] for m in metadata.values()}
     if len(datasets)!=1:reason='WAIT_DATASET_SCOPE'
   if reason:
    item['research_admission']=reason;counts['unsupported']+=1;continue
   dataset=next(iter(datasets));field=fields[0]
   base={'alpha':aid,'expr':expr,'settings':settings,'mode':'FULL','status':'OK','color':item['color'],
         **{key:metrics.get(key) for key in ('sharpe','fitness','turnover')},'checks':metrics.get('checks') or []}
   record={'dataset':dataset,'field':field,'settings':settings,'metadata':metadata,'base':base,
           'ts':datetime.fromtimestamp(item['at'],timezone(timedelta(hours=8))).isoformat(),
           'user_mark_evidence':item['evidence']}
   eid=_snapshot(self.s,'platform:user-mark-seed:'+aid,record)
   task=self.s.add_task('user-mark-source:'+aid+':'+item['color'],'depth','USA/TOP3000/1/'+dataset+'/'+field,
       {'dataset':dataset,'field':field,'settings':settings,'source_evidence':eid,
        'user_mark':self.lookup(aid,item['at']),'goal':'用户人工标记的待调优原式，保留完整实测对照。'})
   item['research_task']=task;item['research_admission']='QUEUED_OR_RETAINED'
   counts['queued' if self.s.task(task)['state']=='QUEUED' else 'retained']+=1
  self.save();return counts
