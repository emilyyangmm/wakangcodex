import requests,pathlib,json,time,datetime,sys
root=pathlib.Path('/Users/emily/Downloads/brain-lab');out=root/'tracking/continuous_theme_20261129';b='https://api.worldquantbrain.com';i=sys.argv[1];c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status()
def save(n,d):(out/n).write_text(json.dumps(d,ensure_ascii=False,indent=2))
def read(url,**kwargs):
 for retry in range(12):
  r=s.get(url,timeout=40,**kwargs)
  if r.status_code!=429:return r
  wait=max(60,float(r.headers.get('Retry-After') or 60));print('READ_RATE_BACKOFF',wait,flush=True);time.sleep(wait)
 raise RuntimeError('Read throttled repeatedly; preserve pending submission')
def get(i):
 r=read(b+'/alphas/'+i);r.raise_for_status();a=r.json();save(i+'_final_live.json',a);return a
def valid(a):return a.get('color')!='RED' and not a.get('dateSubmitted') and not any(x['result']=='FAIL' for x in (a.get('is') or {}).get('checks',[]))
r=read(b+'/users/self/alphas',params={'limit':100,'offset':0,'status':'ACTIVE','order':'-dateSubmitted'});r.raise_for_status()
for a in r.json().get('results',[]):
 d=a.get('dateSubmitted')
 if d and datetime.datetime.fromisoformat(d.replace('Z','+00:00')).astimezone(datetime.timezone(datetime.timedelta(hours=8))).date()==datetime.date(2026,11,29):print('ALREADY_SUBMITTED_TODAY',a['id'],flush=True);raise SystemExit
# Do not race a prior unresolved submission from this task.
for p in out.glob('*_submit_initial.json'):
 if p.name==i+'_submit_initial.json':continue
 d=json.loads(p.read_text());q=out/(p.name.replace('_submit_initial','_submit_progress'))
 if d.get('http') in (200,201,202) and (not q.exists() or json.loads(q.read_text()).get('http') not in (400,403,422)):
  raise RuntimeError('Unresolved submission must be resumed first: '+p.name)
a=get(i);assert valid(a);assert a['settings'].get('simulationMode')=='FULL';assert any('SINGLE_DATA_SET' in c.get('id','') for c in a.get('classifications',[]))
arc=out/(i+'_arc_receipt.json')
if not arc.exists():
 evidence=out/'LL8gp9r2_arc_progress.json'
 if 'debt_coverage_ratio_metric2' in a['regular']['code'] and evidence.exists() and 'must have more than one region' in json.loads(evidence.read_text()).get('message',''):
  d={'precheck':'UNSUPPORTED_REGIONS','evidence':evidence.name,'reason':'Same field already failed ARC region-count validation on the platform'};save(arc.name,d);print('ARC_UNSUPPORTED_CONFIRMED',i,flush=True)
 else:
  st=dict(a['settings']);st.update(region='ALL',universe='LARGE');payload={'type':'REGION_AGNOSTIC','settings':st,'regular':a['regular']['code']};save(i+'_arc_payload.json',payload);r=s.post(b+'/simulations',json=payload,timeout=60);d={'http':r.status_code,'location':r.headers.get('Location'),'body':r.text};save(arc.name,d);print('ARC_ATTEMPT',i,d,flush=True)
d=json.loads(arc.read_text())
if d.get('location'):
 for _ in range(180):
  time.sleep(10);r=s.get(d['location'],timeout=40);r.raise_for_status();j=r.json() if r.content.strip() else {};save(i+'_arc_progress.json',j)
  if j.get('alpha'):
   parent=get(j['alpha']);ok=[]
   for k in parent.get('children',[]):
    child=get(k if isinstance(k,str) else k['id']);m=child.get('is') or {}
    if valid(child) and m.get('sharpe',0)>=1.58 and m.get('fitness',0)>=1:ok.append(child['id'])
   save(i+'_arc_quality.json',{'parent':parent['id'],'base_eligible_children':ok})
   if len(ok)>=2:i=parent['id']
   break
  if j.get('status') in ('ERROR','FAIL','CANCELLED'):break
 else:raise RuntimeError('ARC unresolved; preserve simulation, do not submit original yet')
else:assert d.get('http') in (400,403,422,429) or d.get('precheck')=='UNSUPPORTED_REGIONS','Unknown ARC creation outcome'
a=get(i);assert valid(a)
p=out/(i+'_submit_initial.json')
if not p.exists():
 r=s.post(b+'/alphas/'+i+'/submit',timeout=60);d={'http':r.status_code,'body':r.text,'time':datetime.datetime.now().astimezone().isoformat()};save(p.name,d);print('REAL_SUBMISSION',i,d,flush=True)
else:d=json.loads(p.read_text());print('RESUME_EXISTING_SUBMISSION',i,d.get('http'),flush=True)
if d.get('http') not in (200,201,202):raise SystemExit
for attempt in range(180):
 time.sleep(5);a=get(i)
 if a.get('status')=='ACTIVE' and a.get('dateSubmitted'):
  save('SUCCESS.json',a);(root/'tracking/submit_one_20261129/SUCCESS.json').write_text(json.dumps(a,indent=2));print('VERIFIED_SUCCESS',i,a['dateSubmitted'],flush=True);break
 r=read(b+'/alphas/'+i+'/submit');save(i+'_submit_progress.json',{'http':r.status_code,'body':r.text,'time':datetime.datetime.now().astimezone().isoformat()})
 if r.status_code in (400,403,422):
  d=r.json() if r.content.strip() else {};print('REJECTED',i,[(c['name'],c.get('value')) for c in d.get('is',{}).get('checks',[]) if c.get('result')=='FAIL'],flush=True);break
 if r.status_code==429:time.sleep(max(60,float(r.headers.get('Retry-After') or 60)))
 if attempt%6==0:print('FINAL_PENDING',i,r.status_code,flush=True)
else:raise RuntimeError('Submission still unresolved; resume GET only, no other submission')
