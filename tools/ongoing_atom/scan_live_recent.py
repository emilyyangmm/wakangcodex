import pathlib,json,requests,time
out=pathlib.Path('tracking/continuous_theme_20261129');b='https://api.worldquantbrain.com';c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status();known=json.loads(pathlib.Path('tracking/usa_atom_pc_watch_20261128/latest.json').read_text());candidates=[]
for offset in range(0,500,100):
 params={'limit':100,'offset':offset,'status':'UNSUBMITTED','settings.region':'USA','type':'REGULAR','order':'-dateCreated','is.turnover>':.15,'is.turnover<':.3,'is.fitness>':1,'is.sharpe>':1.58}
 for _ in range(6):
  r=s.get(b+'/users/self/alphas',params=params,timeout=40)
  if r.status_code!=429:break
  print('SCAN_BACKOFF',flush=True);time.sleep(max(60,float(r.headers.get('Retry-After') or 60)))
 r.raise_for_status();d=r.json();(out/('live_recent_'+str(offset)+'.json')).write_text(json.dumps(d,indent=2));rows=d.get('results',[])
 for a in rows:
  if a.get('dateCreated','')<'2026-11-26':continue
  m=a.get('is') or {};checks={x['name']:x for x in m.get('checks',[])}
  if a.get('color')=='RED' or a.get('settings',{}).get('simulationMode')!='FULL' or any(x.get('result')=='FAIL' for x in m.get('checks',[])):continue
  if checks.get('CONCENTRATED_WEIGHT',{}).get('result')!='PASS' or checks.get('LOW_2Y_SHARPE',{}).get('result')!='PASS':continue
  if not any('SINGLE_DATA_SET' in x.get('id','') for x in a.get('classifications',[])):continue
  pc=(known.get(a['id']+'_prod') or {}).get('max')
  if pc is not None and pc>.7:continue
  candidates.append(a);print('REVIEW',a['id'],m['sharpe'],m['fitness'],m['turnover'],a['regular']['code'][:230],flush=True)
 print('PAGE',offset,'last_date',rows[-1].get('dateCreated') if rows else None,flush=True)
 if not rows or rows[-1].get('dateCreated','')<'2026-11-26':break
(out/'live_recent_eligible.json').write_text(json.dumps(candidates,indent=2))
