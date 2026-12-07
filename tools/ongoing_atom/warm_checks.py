import pathlib,json,requests,time
out=pathlib.Path('tracking/continuous_theme_20261129');b='https://api.worldquantbrain.com';ids=['0mG8LM76','e71rPxrz','rK0WnqAE','akRO8lk2'];c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status();done=set()
for turn in range(12):
 for i in ids:
  if i in done:continue
  r=s.get(b+'/alphas/'+i+'/check',timeout=40);d=r.json() if r.content.strip() and 'json' in r.headers.get('Content-Type','') else None;(out/(i+'_independent_check.json')).write_text(json.dumps({'http':r.status_code,'data':d,'retry_after':r.headers.get('Retry-After')},indent=2))
  if r.status_code==429:print('CHECK_BACKOFF',flush=True);time.sleep(max(60,float(r.headers.get('Retry-After') or 60)));break
  if isinstance(d,dict) and isinstance(d.get('is'),dict):
   checks=d['is'].get('checks',[]);fails=[(x['name'],x.get('value')) for x in checks if x.get('result')=='FAIL'];pending=[x['name'] for x in checks if x.get('result') not in ('PASS','WARNING','FAIL')];print('CHECK_DATA',i,'fails',fails,'unresolved',pending,flush=True)
   if fails or (checks and not pending):done.add(i)
  time.sleep(2)
 if len(done)==len(ids):break
 time.sleep(30)
