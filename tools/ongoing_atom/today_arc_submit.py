import requests,json,pathlib,time,datetime
root=pathlib.Path('/Users/emily/Downloads/brain-lab');out=root/'tracking/submit_one_20261129';base='https://api.worldquantbrain.com'
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(base+'/authentication',timeout=30).raise_for_status()
def save(name,d): (out/name).write_text(json.dumps(d,ensure_ascii=False,indent=2))
def get(path):
 r=s.get(base+path,timeout=45);r.raise_for_status();return r.json() if r.content.strip() else {}
def detail(i):
 a=get('/alphas/'+i);save(i+'_live.json',a);return a
def good(a):return a.get('color')!='RED' and not a.get('dateSubmitted') and not any(c.get('result')=='FAIL' for c in (a.get('is') or {}).get('checks',[]))
def submit(i):
 a=detail(i)
 if not good(a):return False
 print('FINAL_SUBMISSION',i,flush=True)
 r=s.post(base+'/alphas/'+i+'/submit',timeout=60);save(i+'_submission_initial.json',{'http':r.status_code,'body':r.text,'time':datetime.datetime.now().astimezone().isoformat()});print('SUBMIT_HTTP',i,r.status_code,r.text[:500],flush=True)
 if r.status_code not in (200,201,202):return False
 for n in range(90):
  time.sleep(4);a=detail(i)
  if a.get('status')=='ACTIVE' and a.get('dateSubmitted'):
   save('SUCCESS.json',a);print('VERIFIED_SUCCESS',i,a['dateSubmitted'],flush=True);return True
  r=s.get(base+'/alphas/'+i+'/submit',timeout=40);save(i+'_submission_progress.json',{'http':r.status_code,'body':r.text});print('SUBMIT_PROGRESS',i,r.status_code,r.text[:250],flush=True)
  if r.status_code in (400,403,422):return False
 raise RuntimeError('Submission unresolved; do not submit another candidate')
# Prevent a second submission today, including another device.
r=get('/users/self/alphas?limit=100&offset=0&status=ACTIVE&order=-dateSubmitted')
for a in r.get('results',[]):
 d=a.get('dateSubmitted')
 if d and datetime.datetime.fromisoformat(d.replace('Z','+00:00')).astimezone(datetime.timezone(datetime.timedelta(hours=8))).date()==datetime.date(2026,11,29):
  save('EXISTING_TODAY_SUBMISSION.json',a);print('ALREADY_SUBMITTED_TODAY',a['id'],flush=True);raise SystemExit
ids=['1YGJRabR','j2VnLVJE','6XGRbQep','2rGvEG2b','RR5rWN6o']
for i in ids:
 a=detail(i)
 if not good(a):continue
 settings=dict(a['settings']);settings.update(region='ALL',universe='LARGE')
 payload={'type':'REGION_AGNOSTIC','settings':settings,'regular':a['regular']['code']};save(i+'_arc_payload.json',payload)
 r=s.post(base+'/simulations',json=payload,timeout=60);save(i+'_arc_receipt.json',{'http':r.status_code,'location':r.headers.get('Location'),'body':r.text});print('ARC_POST',i,r.status_code,r.text[:400],flush=True)
 if r.status_code==429:
  print('ARC_CAPACITY_BLOCKED_FALLBACK',flush=True);break
 if r.status_code!=201:continue
 loc=r.headers.get('Location');assert loc
 for n in range(180):
  time.sleep(10);r=s.get(loc,timeout=45);r.raise_for_status();d=r.json() if r.content.strip() else {};save(i+'_arc_progress.json',d)
  if d.get('alpha'):
   parent=detail(d['alpha']);print('ARC_PARENT',parent['id'],json.dumps(parent)[:2500],flush=True)
   if good(parent) and submit(parent['id']):raise SystemExit
   break
  if d.get('status') in ('ERROR','FAIL','CANCELLED'):print('ARC_FAILED',d,flush=True);break
 else:raise RuntimeError('ARC not completed; preserve job and resume, no fallback submission yet')
for i in ids:
 if submit(i):raise SystemExit
print('NO_SUCCESS_CONTINUE_RESEARCH',flush=True)
