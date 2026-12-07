import json,pathlib,requests,time,datetime,sys
out=pathlib.Path('tracking/continuous_theme_20261129');b='https://api.worldquantbrain.com';c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status()
def read(url):
 for _ in range(12):
  r=s.get(url,timeout=40)
  if r.status_code!=429:return r
  print('ARC_READ_BACKOFF',flush=True);time.sleep(max(60,float(r.headers.get('Retry-After') or 60)))
 raise RuntimeError('Preserve pending ARC; reads remain throttled')
i=sys.argv[1] if len(sys.argv)>1 else 'YPa7xP1M';r=read(b+'/alphas/'+i);r.raise_for_status();a=r.json();(out/(i+'_parent_live.json')).write_text(json.dumps(a,indent=2));assert a.get('color')!='RED' and not a.get('dateSubmitted');good=[]
for k in a.get('children',[]):
 k=k if isinstance(k,str) else k['id'];r=read(b+'/alphas/'+k);r.raise_for_status();d=r.json();(out/(k+'_child_live.json')).write_text(json.dumps(d,indent=2));m=d.get('is') or {};fail=[x for x in m.get('checks',[]) if x.get('result')=='FAIL'];print('CHILD',k,d.get('color'),d.get('settings',{}).get('region'),m.get('sharpe'),m.get('fitness'),'FAIL',[(x['name'],x.get('value')) for x in fail],flush=True)
 if d.get('color')!='RED' and not fail and m.get('sharpe',0)>=1.58 and m.get('fitness',0)>=1:good.append(k)
print('ARC_GOOD_BASE_CHILDREN',len(good),flush=True)
if len(good)<2:raise SystemExit
# This is the real authorized submission, never a dry run.
p=out/(i+'_submit_initial.json')
if p.exists():
 prior=json.loads(p.read_text());assert prior.get('http') in (200,201,202),'Prior submission rejected; do not repost'
else:
 r=read(b+'/users/self/alphas?limit=100&offset=0&status=ACTIVE&order=-dateSubmitted');r.raise_for_status()
 for row in r.json().get('results',[]):
  date=row.get('dateSubmitted')
  if date and datetime.datetime.fromisoformat(date.replace('Z','+00:00')).astimezone(datetime.timezone(datetime.timedelta(hours=8))).date()==datetime.date(2026,11,29):raise SystemExit('A submission already succeeded today: '+row['id'])
 r=s.post(b+'/alphas/'+i+'/submit',timeout=60);p.write_text(json.dumps({'http':r.status_code,'body':r.text,'time':datetime.datetime.now().astimezone().isoformat()}));print('ARC_SUBMIT',r.status_code,r.text[:1000],flush=True)
 if r.status_code not in (200,201,202):raise SystemExit
for _ in range(120):
 time.sleep(5);r=read(b+'/alphas/'+i);r.raise_for_status();d=r.json();(out/(i+'_parent_live.json')).write_text(json.dumps(d,indent=2))
 if d.get('status')=='ACTIVE' and d.get('dateSubmitted'):
  (out/'SUCCESS.json').write_text(json.dumps(d,indent=2));print('VERIFIED_ARC_SUCCESS',i,d['dateSubmitted'],flush=True);break
 r=read(b+'/alphas/'+i+'/submit');(out/(i+'_submit_progress.json')).write_text(json.dumps({'http':r.status_code,'body':r.text}));print('ARC_PROGRESS',r.status_code,r.text[:160],flush=True)
 if r.status_code in (400,403,422):break
