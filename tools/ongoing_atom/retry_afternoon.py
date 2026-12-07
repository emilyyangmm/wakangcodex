import subprocess,sys,pathlib,json,time,datetime
root=pathlib.Path('/Users/emily/Downloads/brain-lab');out=root/'tracking/afternoon_20261129/run01'
for attempt in range(12):
 p=out/'receipt.json'
 if p.exists():
  d=json.loads(p.read_text())
  if d.get('http')==429 and not d.get('location'):
   time.sleep(min(300,120+attempt*15));p.rename(out/('rejected_'+datetime.datetime.now().strftime('%H%M%S')+'.json'))
  elif not d.get('location'):break
 r=subprocess.run([sys.executable,'-u',str(root/'tools/ongoing_atom/afternoon_tune.py')],cwd=root)
 if r.returncode==0:break
 if not p.exists() or json.loads(p.read_text()).get('http')!=429:break
