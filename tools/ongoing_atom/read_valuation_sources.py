import pathlib,json,requests,time
out=pathlib.Path('tracking/continuous_theme_20261129');b='https://api.worldquantbrain.com';c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status()
def read(path,params=None):
 for _ in range(8):
  r=s.get(b+path,params=params,timeout=35)
  if r.status_code!=429:r.raise_for_status();return r.json()
  print('VALUATION_READ_BACKOFF',flush=True);time.sleep(max(60,float(r.headers.get('Retry-After') or 60)))
 raise RuntimeError('Read remains throttled')
for i in ['pwW1zYO3','E5mrbmL1']:
 a=read('/alphas/'+i);(out/(i+'_source.json')).write_text(json.dumps(a,indent=2));print('VALUATION_SOURCE',i,a.get('color'),a['is'].get('sharpe'),a['is'].get('fitness'),[(x['name'],x.get('value')) for x in a['is']['checks'] if x['result']=='FAIL'],flush=True)
for field in ['pe_ratio_trailing_4q','price_to_smartest_ratio_fy1_earnings']:
 a=read('/data-fields',{'instrumentType':'EQUITY','region':'USA','universe':'TOP3000','delay':1,'search':field,'limit':20});items=[d for d in a.get('results',[]) if d.get('id')==field];(out/(field+'_metadata.json')).write_text(json.dumps(items,indent=2));print('VALUATION_METADATA',[(d.get('id'),d.get('description'),d.get('coverage'),d.get('type')) for d in items],flush=True)
