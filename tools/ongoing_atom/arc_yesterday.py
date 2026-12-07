import json,pathlib,requests,time
root=pathlib.Path('/Users/emily/Downloads/brain-lab');out=root/'tracking/submit_one_20261129';b='https://api.worldquantbrain.com'
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status()
a=s.get(b+'/alphas/wpNnkad2',timeout=30).json();assert a.get('color')!='RED';assert a.get('dateSubmitted')
p=out/'arc_yesterday_receipt.json'
if p.exists():d=json.loads(p.read_text());loc=d.get('location');assert loc,'Review old receipt before repost'
else:
 r=s.post(b+'/simulations',json=json.loads((out/'yesterday_passed_arc_payload.json').read_text()),timeout=60);d={'http':r.status_code,'location':r.headers.get('Location'),'body':r.text[:2000]};p.write_text(json.dumps(d));print(d,flush=True);r.raise_for_status();loc=d['location']
for _ in range(90):
 r=s.get(loc,timeout=40);r.raise_for_status();d=r.json() if r.content.strip() else {}; (out/'arc_yesterday_progress.json').write_text(json.dumps(d,indent=2))
 if not r.headers.get('Retry-After') and d.get('status') not in ['RUNNING','PENDING']:
  print('ARC_RESULT',d,flush=True)
  if d.get('alpha'):
   a=s.get(b+'/alphas/'+d['alpha'],timeout=35).json();(out/'arc_yesterday_detail.json').write_text(json.dumps(a,indent=2));print('PARENT',json.dumps(a)[:10000],flush=True)
  break
 time.sleep(15)
