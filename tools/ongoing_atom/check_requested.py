import pathlib,json,requests,time,datetime
root=pathlib.Path('/Users/emily/Downloads/brain-lab');out=root/'tracking/continuous_theme_20261129/requested_check_1YG7YOgQ';out.mkdir(exist_ok=True);b='https://api.worldquantbrain.com';aid='1YG7YOgQ';c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status()
def read(path):
 for attempt in range(5):
  r=s.get(b+path,timeout=40)
  if r.status_code!=429:return r
  wait=max(60,float(r.headers.get('Retry-After') or 60));print('BACKOFF',wait,flush=True);time.sleep(wait)
 raise RuntimeError('Read remains throttled')
r=read('/alphas/'+aid);r.raise_for_status();a=r.json();(out/'detail.json').write_text(json.dumps(a,indent=2));print('DETAIL',a.get('color'),a.get('status'),a.get('settings',{}).get('simulationMode'),flush=True)
for path,name in [('/check','check'),('/correlations/prod','prod'),('/correlations/self','self')]:
 for attempt in range(6):
  r=read('/alphas/'+aid+path);data=r.json() if r.content.strip() and 'json' in r.headers.get('Content-Type','') else None;row={'http':r.status_code,'time':datetime.datetime.now().astimezone().isoformat(),'data':data,'retry_after':r.headers.get('Retry-After')};(out/(name+'.json')).write_text(json.dumps(row,indent=2))
  if data is not None:
   if name=='check':print('CHECK',[(c.get('name'),c.get('result'),c.get('value')) for c in data.get('is',{}).get('checks',[])],flush=True)
   else:print('CORRELATION',name,data.get('max'),flush=True)
   break
  if r.status_code!=200:print('HTTP',name,r.status_code,flush=True);break
  time.sleep(max(2,float(r.headers.get('Retry-After') or 2)))
 else:print('PENDING_EMPTY',name,flush=True)
print('DONE_READ_ONLY_NO_SUBMISSION',flush=True)
