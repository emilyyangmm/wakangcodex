import pathlib,json,subprocess,sys,time
root=pathlib.Path('/Users/emily/Downloads/brain-lab');kind=sys.argv[1];out=root/'tracking/continuous_theme_20261129'/kind
for attempt in range(60):
 if (out/'policy_rejected.json').exists():raise SystemExit('Stopped: user category filter')
 if (out/'validation_failure.json').exists():raise SystemExit('Stopped: expression type validation failed')
 p=out/'receipt.json'
 if p.exists():
  d=json.loads(p.read_text())
  if not d.get('location'):
   if d.get('http')!=429:raise SystemExit('Non-retryable receipt; inspect')
   wait=max(60,float(d.get('retry_after') or 60));print('BACKOFF',kind,wait,flush=True);time.sleep(wait);p.rename(out/('rejected_'+str(int(time.time()))+'.json'))
 r=subprocess.run([sys.executable,'-u',str(root/'tools/ongoing_atom/new_shape_batch.py'),kind],cwd=root)
 if (out/'results.json').exists():break
 if p.exists() and json.loads(p.read_text()).get('location'):
  print('Accepted simulation preserved; resume collector GET only',kind,flush=True);time.sleep(60);continue
 if r.returncode:print('WORKER_ERROR',kind,r.returncode,flush=True);time.sleep(60)
