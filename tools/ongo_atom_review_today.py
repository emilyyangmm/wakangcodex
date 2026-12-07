import json,pathlib,requests,time
root=pathlib.Path('/Users/emily/Downloads/brain-lab');out=root/'tracking/submit_one_20261129';out.mkdir(exist_ok=True);b='https://api.worldquantbrain.com'
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status()
for aid in ['j2VnLVJE','6XGRbQep','mLKqkNVp','0mGQ5XE2','KPVLanrj','RR5rWN6o']:
 r=s.get(b+'/alphas/'+aid,timeout=35);r.raise_for_status();a=r.json();(out/(aid+'_detail.json')).write_text(json.dumps(a,indent=2));print('DETAIL',aid,a.get('color'),a.get('status'),a.get('is',{}).get('sharpe'),flush=True)
 if a.get('color')=='RED' or a.get('dateSubmitted'):continue
 for endpoint in ['check','correlations/self','correlations/prod']:
  for attempt in range(4):
   r=s.get(b+'/alphas/'+aid+'/'+endpoint,timeout=35);d=r.json() if r.status_code==200 and r.content.strip() else None
   if d is not None:
    (out/(aid+'_'+endpoint.rsplit('/',1)[-1]+'.json')).write_text(json.dumps(d,indent=2));print(aid,endpoint,json.dumps(d)[:4500],flush=True);break
   if r.status_code!=200:print(aid,endpoint,r.status_code,flush=True);break
   time.sleep(max(2,float(r.headers.get('Retry-After') or 2)))
