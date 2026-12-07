import pathlib,json,requests,time
root=pathlib.Path('/Users/emily/Downloads/brain-lab');base='https://api.worldquantbrain.com';out=root/'tracking/usa_atom_free_layer_20261129';out.mkdir(exist_ok=True)
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(base+'/authentication',timeout=30).raise_for_status()
a=s.get(base+'/alphas/2rGvEG2b',timeout=30).json();assert a.get('color')!='RED';e=a['regular']['code'];st=a['settings'];assert st['simulationMode']=='FULL'
f='long_term_technical_valuation_model_2';free=json.loads((root/'foundation/free_fields_usa_top3000_d1.json').read_text());assert f in free['zero_fields']
cases=[f'group_neutralize({e},subindustry)',f'group_neutralize({e},exchange)',f'group_neutralize(group_neutralize({e},subindustry),exchange)']
payload=[{'type':'REGULAR','regular':x,'settings':st} for x in cases];(out/'plan.json').write_text(json.dumps(payload,indent=2))
receipt=out/'receipt.json'
if receipt.exists():loc=json.loads(receipt.read_text())['location']
else:
 r=s.post(base+'/simulations',json=payload,timeout=60);receipt.write_text(json.dumps({'http':r.status_code,'location':r.headers.get('Location'),'quota':{k:v for k,v in r.headers.items() if 'ratelimit' in k.lower()}}));r.raise_for_status();loc=r.headers['Location']
for _ in range(90):
 r=s.get(loc,timeout=35);r.raise_for_status();d=r.json() if r.content.strip() else {}; (out/'progress.json').write_text(json.dumps(d))
 if not r.headers.get('Retry-After') and d.get('status') not in ['RUNNING','PENDING']:
  results=[]
  for child in d.get('children',[]):
   url=child if child.startswith('http') else base+'/simulations/'+child;j=s.get(url,timeout=35).json()
   if j.get('alpha'):
    a=s.get(base+'/alphas/'+j['alpha'],timeout=35).json();results.append(a);(out/(a['id']+'.json')).write_text(json.dumps(a,indent=2));print(a['id'],a.get('is'),flush=True)
  (out/'results.json').write_text(json.dumps(results,indent=2));break
 time.sleep(20)
