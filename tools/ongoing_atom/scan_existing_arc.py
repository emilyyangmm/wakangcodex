import pathlib,json,requests
out=pathlib.Path('tracking/continuous_theme_20261129');b='https://api.worldquantbrain.com';c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status()
for params in [{'limit':100,'offset':0,'type':'RA_PARENT','status':'UNSUBMITTED','order':'-dateCreated'},{'limit':100,'offset':0,'settings.region':'ALL','status':'UNSUBMITTED','order':'-dateCreated'}]:
 r=s.get(b+'/users/self/alphas',params=params,timeout=40);print('SCAN',r.status_code,flush=True)
 if r.status_code!=200:print(r.text[:500],flush=True);continue
 d=r.json();items=d.get('results',[]);(out/'existing_arc_scan.json').write_text(json.dumps(d,indent=2));print('COUNT',d.get('count'),'RETURNED',len(items),'TYPES',list({a.get('type') for a in items}),flush=True)
 for a in items:
  if a.get('type')!='RA_PARENT':continue
  checks=(a.get('is') or {}).get('checks',[]);print('PARENT',a['id'],'color',a.get('color'),'children',a.get('children'),'checks',[(x['name'],x['result'],x.get('value')) for x in checks],flush=True)
 break
