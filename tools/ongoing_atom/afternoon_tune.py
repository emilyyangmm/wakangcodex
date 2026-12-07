import requests,json,pathlib,time,datetime,re
root=pathlib.Path('/Users/emily/Downloads/brain-lab');out=root/'tracking/afternoon_20261129/run01';out.mkdir(exist_ok=True);base='https://api.worldquantbrain.com'
plan=json.loads((out.parent/'13点后首轮计划.json').read_text());cases=plan['cases'];c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c
s.post(base+'/authentication',timeout=30).raise_for_status()
for aid in set(c['source'] for c in cases):
 r=s.get(base+'/alphas/'+aid,timeout=30);r.raise_for_status();a=r.json();assert a.get('color')!='RED';assert not a.get('dateSubmitted');assert any('SINGLE_DATA_SET' in x.get('id','') for x in a.get('classifications',[]))
ops=s.get(base+'/operators',timeout=30);ops.raise_for_status();d=ops.json();valid={o['name'] for o in (d if isinstance(d,list) else d['results'])}
for c in cases:assert not(set(re.findall(r'\b(\w+)\s*\(',c['regular']))-valid)
# One batch, no submission endpoint, and no automatic repost after an ambiguous receipt.
receipt=out/'receipt.json'
if receipt.exists():loc=json.loads(receipt.read_text()).get('location');assert loc,'Previous rejection: inspect before retry'
else:
 state=json.loads((root/'30_runs/smart_usa_d1_ra/state.json').read_text());until=state.get('throttle_until',0)
 while time.time()<until:time.sleep(min(15,until-time.time()))
 r=s.post(base+'/simulations',json=[{'type':'REGULAR','regular':c['regular'],'settings':c['settings']} for c in cases],timeout=60)
 result={'http':r.status_code,'location':r.headers.get('Location'),'retry_after':r.headers.get('Retry-After'),'quota':{k:v for k,v in r.headers.items() if 'limit' in k.lower()},'error':r.text[:500] if r.status_code!=201 else None,'time':datetime.datetime.now().astimezone().isoformat()};receipt.write_text(json.dumps(result,indent=2));print('RECEIPT',result,flush=True);r.raise_for_status();loc=result['location']
start=time.time()
while time.time()-start<1800:
 r=s.get(loc,timeout=35);r.raise_for_status();d=r.json() if r.content.strip() else {}; (out/'progress.json').write_text(json.dumps(d,indent=2))
 if not r.headers.get('Retry-After') and d.get('status') not in ['PENDING','RUNNING']:
  ids=[d['alpha']] if d.get('alpha') else []
  for child in d.get('children',[]):
   u=child if isinstance(child,str) else child['id'];u=u if u.startswith('http') else base+'/simulations/'+u;j=s.get(u,timeout=35).json()
   if j.get('alpha'):ids.append(j['alpha'])
  results=[]
  for aid in ids:
   a=s.get(base+'/alphas/'+aid,timeout=35).json();results.append(a);(out/(aid+'.json')).write_text(json.dumps(a,indent=2));m=a.get('is') or {};print('RESULT',aid,m.get('sharpe'),m.get('fitness'),m.get('turnover'),[x for x in m.get('checks',[]) if x.get('result')=='FAIL'],flush=True)
  (out/'results.json').write_text(json.dumps(results,indent=2));break
 time.sleep(15)
