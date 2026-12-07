import pathlib,json,time,subprocess,sys
root=pathlib.Path('/Users/emily/Downloads/brain-lab')
for attempt in range(12):
 s=json.loads((root/'30_runs/smart_usa_d1_ra/state.json').read_text());live=sum(v.get('phase') in ['sending','poll'] for v in s.get('batches',{}).values());print('waiting_for_arc_slot main_batches',live,flush=True)
 if live>=2:time.sleep(30);continue
 p=root/'tracking/submit_one_20261129/arc_yesterday_receipt.json'
 if p.exists():
  d=json.loads(p.read_text())
  if d.get('http')==429 and not d.get('location'):p.rename(p.with_name('arc_rejected_'+str(int(time.time()))+'.json'))
  elif not d.get('location'):break
 r=subprocess.run([sys.executable,'-u','tools/ongoing_atom/arc_yesterday.py'],cwd=root)
 if r.returncode==0:break
 if not p.exists() or json.loads(p.read_text()).get('http')!=429:break
 time.sleep(60)
