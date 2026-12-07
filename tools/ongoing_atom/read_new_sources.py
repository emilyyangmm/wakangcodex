import requests,json,pathlib,concurrent.futures
out=pathlib.Path('tracking/continuous_theme_20261129');out.mkdir(exist_ok=True);b='https://api.worldquantbrain.com';c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status()
for i in ['d59AWkL2','LL8PWRQ1','9qGLoK1d','E5mXQrpG','9qGvjKq9','legrPz8l','pwW1zYO3']:
 r=s.get(b+'/alphas/'+i,timeout=35)
 if r.status_code!=200:print(i,r.status_code,flush=True);continue
 a=r.json();(out/(i+'_source.json')).write_text(json.dumps(a,indent=2));v=a.get('is') or {};print(i,a.get('color'),a.get('regular',{}).get('code'),a.get('settings',{}).get('neutralization'),a.get('settings',{}).get('decay'),v.get('sharpe'),v.get('fitness'),v.get('turnover'),[x['name'] for x in v.get('checks',[]) if x['result']=='FAIL'],flush=True)
r=s.get(b+'/operators',timeout=35);r.raise_for_status();(out/'operators.json').write_text(r.text)
