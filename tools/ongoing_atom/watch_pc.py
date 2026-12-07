import requests,json,pathlib,time,datetime
root=pathlib.Path('/Users/emily/Downloads/brain-lab');out=root/'tracking/usa_atom_pc_watch_20261128';base='https://api.worldquantbrain.com'
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c
s.post(base+'/authentication',timeout=30).raise_for_status()
state=json.loads((out/'latest.json').read_text());due={};blocked=0
while True:
 if time.time()<blocked:time.sleep(min(15,blocked-time.time()));continue
 targets=json.loads((out/'targets.json').read_text())
 for aid in targets:
  if time.time()<blocked:break
  for kind in ['prod','self']:
   k=aid+'_'+kind;pc=state.get(aid+'_prod') or {}
   if kind=='self' and not (isinstance(pc.get('max'),(float,int)) and pc['max']<=.7):continue
   if isinstance((state.get(k) or {}).get('max'),(float,int)) or time.time()<due.get(k,0):continue
   try:
    for attempt in range(4):
     r=s.get(base+'/alphas/'+aid+'/correlations/'+kind,timeout=35)
     if r.status_code==401:
      auth=s.post(base+'/authentication',timeout=30)
      if auth.status_code==429:
       blocked=time.time()+max(60,float(auth.headers.get('Retry-After') or 60));break
      auth.raise_for_status()
      r=s.get(base+'/alphas/'+aid+'/correlations/'+kind,timeout=35)
     d=r.json() if r.content.strip() and 'json' in r.headers.get('Content-Type','') else None
     row={'alpha':aid,'kind':kind,'http':r.status_code,'time':datetime.datetime.now().astimezone().isoformat(),'data':d,'max':d.get('max') if isinstance(d,dict) else None,'retry_after':r.headers.get('Retry-After')}
     state[k]=row;(out/'latest.json').write_text(json.dumps(state,indent=2))
     with (out/'polls.jsonl').open('a') as f:f.write(json.dumps(row)+'\n')
     if r.status_code==429:
      blocked=time.time()+max(60,float(r.headers.get('Retry-After') or 0),float(r.headers.get('RateLimit-Reset') or 0));print('THROTTLED',aid,kind,flush=True);break
     if row['max'] is not None:print('VALUE',aid,kind,row['max'],flush=True);break
     if r.status_code!=200:break
     if attempt<3:time.sleep(max(2,float(r.headers.get('Retry-After') or 2)))
    due[k]=time.time()+30
   except (requests.RequestException,ValueError) as e:due[k]=time.time()+120;print(type(e).__name__,aid,flush=True)
   time.sleep(4)
  if time.time()<blocked:break
 (out/'heartbeat.json').write_text(json.dumps({'time':datetime.datetime.now().astimezone().isoformat(),'targets':len(targets),'submitted':False}))
 time.sleep(5)
