import pathlib,json,requests,time
R=pathlib.Path(__file__).resolve().parents[2];O=R/'tracking/focused_checks_20261130';O.mkdir(exist_ok=True)
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post('https://api.worldquantbrain.com/authentication',timeout=30).raise_for_status()
for aid in ['j2VgMpnj','e71rPxrz','3qGApwgg','YPlA73Jq','legW5KK5']:
 for endpoint in ['check','correlations/prod']:
  r=s.get('https://api.worldquantbrain.com/alphas/'+aid+'/'+endpoint,timeout=40);d=r.json() if r.content.strip() and 'json' in r.headers.get('Content-Type','') else None;(O/(aid+'_'+endpoint.replace('/','_')+'.json')).write_text(json.dumps({'http':r.status_code,'data':d,'retry_after':r.headers.get('Retry-After')},indent=2));print(aid,endpoint,r.status_code,'max',d.get('max') if isinstance(d,dict) else None,'checks',[(x.get('name'),x.get('result'),x.get('value')) for x in (d.get('is',{}).get('checks',[]) if isinstance(d,dict) else []) if x.get('result')=='FAIL'],flush=True)
  if r.status_code==429:time.sleep(max(60,float(r.headers.get('Retry-After') or 60)))
  else:time.sleep(3)
