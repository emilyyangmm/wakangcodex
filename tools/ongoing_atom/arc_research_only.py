"""ARC availability and simulation only. Never submits an alpha."""
import pathlib,json,requests,time,datetime
R=pathlib.Path(__file__).resolve().parents[2];O=R/'tracking/cross_machine_20261130/arc';O.mkdir(exist_ok=True);B='https://api.worldquantbrain.com'
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(B+'/authentication',timeout=30).raise_for_status()
for aid,field in [('ZYXo7VM1','rsk59_shortinterestpct'),('WjYVApVo','mean_surprise_value_fxadj_eps_reported_quarterly16')]:
 dest=O/aid;dest.mkdir(exist_ok=True);a=json.loads((O.parent/(aid+'.json')).read_text());st={**a['settings'],'region':'ALL','universe':'LARGE'};payload={'type':'REGION_AGNOSTIC','settings':st,'regular':a['regular']['code']};(dest/'payload.json').write_text(json.dumps(payload,indent=2))
 p=dest/'receipt.json'
 if p.exists():
  rec=json.loads(p.read_text());loc=rec.get('location')
  if not loc:print(aid,'previous rejected request preserved',flush=True);continue
 else:
  r=s.get(B+'/data-fields',params={'instrumentType':'EQUITY','region':'ALL','universe':'LARGE','delay':1,'search':field,'limit':50},timeout=40)
  evidence={'http':r.status_code,'time':datetime.datetime.now().astimezone().isoformat(),'field':field,'data':r.json() if r.content.strip() else None};(dest/'coverage.json').write_text(json.dumps(evidence,indent=2))
  if r.status_code!=200:print(aid,'coverage not confirmed',r.status_code,flush=True);continue
  exact=[x for x in r.json().get('results',[]) if x.get('id')==field]
  if not exact:print(aid,'ALL/LARGE field not available; no simulation posted',flush=True);continue
  r=s.post(B+'/simulations',json=payload,timeout=60);rec={'http':r.status_code,'location':r.headers.get('Location'),'body':r.text,'time':datetime.datetime.now().astimezone().isoformat()};p.write_text(json.dumps(rec,indent=2));loc=rec['location'];print(aid,'ARC_POST',r.status_code,flush=True)
  if not loc:continue
 for _ in range(90):
  r=s.get(loc,timeout=40)
  if r.status_code==429:time.sleep(max(60,float(r.headers.get('Retry-After') or 60)));continue
  r.raise_for_status();d=r.json() if r.content.strip() else {}; (dest/'progress.json').write_text(json.dumps(d,indent=2))
  if d.get('alpha') or d.get('status') in ['ERROR','FAIL','CANCELLED','COMPLETE']:
   print(aid,'ARC_RESULT',str(d)[:1000],flush=True);break
  time.sleep(max(5,float(r.headers.get('Retry-After') or 5)))
