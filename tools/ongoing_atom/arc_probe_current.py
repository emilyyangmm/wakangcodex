import json,pathlib,requests,time,sys,subprocess,datetime
root=pathlib.Path('/Users/emily/Downloads/brain-lab');out=root/'tracking/continuous_theme_20261129';i=sys.argv[1];b='https://api.worldquantbrain.com';c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status();r=s.get(b+'/alphas/'+i,timeout=35);r.raise_for_status();a=r.json();assert a.get('color')!='RED';assert not any(x['result']=='FAIL' for x in a['is']['checks']);st=dict(a['settings']);st.update(region='ALL',universe='LARGE');payload={'type':'REGION_AGNOSTIC','settings':st,'regular':a['regular']['code']};(out/(i+'_arc_payload.json')).write_text(json.dumps(payload,indent=2));p=out/(i+'_arc_probe_receipt.json')
def control(op):subprocess.run([sys.executable,'tools/smart_ai.py','--name','usa_d1_ra','--author','Codex','add',json.dumps({'op':op,'reason':'ARC候选临时让出跨区槽位；配置仍为6槽，受理后恢复'},ensure_ascii=False)],cwd=root,check=True,stdout=subprocess.DEVNULL)
if p.exists() and json.loads(p.read_text()).get('location'):loc=json.loads(p.read_text())['location']
else:
 control('pause');print('ARC_RESERVING_CAPACITY',i,flush=True)
 try:
  loc=None
  for attempt in range(12):
   state=json.loads((root/'30_runs/smart_usa_d1_ra/state.json').read_text());live=sum(v.get('phase') in ('poll','sending') for v in state.get('batches',{}).values())
   if not state.get('ai',{}).get('paused') or live>2:print('DRAIN_BROAD_INFLIGHT',live,flush=True);time.sleep(30);continue
   r=s.post(b+'/simulations',json=payload,timeout=60);d={'http':r.status_code,'location':r.headers.get('Location'),'body':r.text,'time':datetime.datetime.now().astimezone().isoformat()};(out/(i+'_arc_probe_attempt_'+str(attempt)+'.json')).write_text(json.dumps(d,indent=2));p.write_text(json.dumps(d,indent=2));print('ARC_PROBE_POST',i,d,flush=True)
   if r.status_code==201:loc=d['location'];break
   if r.status_code!=429:break
   time.sleep(max(60,float(r.headers.get('Retry-After') or 60)))
 finally:control('resume');print('BROAD_RESUME_6_SLOTS',flush=True)
 if not loc:raise SystemExit
for _ in range(180):
 time.sleep(12);r=s.get(loc,timeout=40)
 if r.status_code==429:time.sleep(max(60,float(r.headers.get('Retry-After') or 60)));continue
 r.raise_for_status();d=r.json() if r.content.strip() else {}; (out/(i+'_arc_probe_progress.json')).write_text(json.dumps(d,indent=2))
 if d.get('alpha'):
  (out/(i+'_arc_parent_ready.json')).write_text(json.dumps({'source':i,'parent':d['alpha']},indent=2));print('ARC_PARENT_READY',d['alpha'],flush=True);break
 if d.get('status') in ('ERROR','FAIL','CANCELLED'):print('ARC_PROBE_FAILED',d,flush=True);break
