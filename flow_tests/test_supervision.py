import json,tempfile,unittest
from pathlib import Path
from research_flow.supervision import follow_up,delivery_priorities

class SupervisionTests(unittest.TestCase):
 def setUp(self):self.root=Path(tempfile.mkdtemp());self.now=100000
 def delivery(self,**extra):
  p=self.root/'30_runs/delivery_watch/latest.json';p.parent.mkdir(parents=True,exist_ok=True)
  p.write_text(json.dumps({'updated':'1970-01-02T03:46:40+00:00','all_assessed':[{'alpha':'a','stage':'PC','ready':False,'color':None,'reasons':['pending']}],'health':[],**extra}))
 def test_wait_persists_and_retry_is_not_completion(self):
  self.delivery();a=follow_up(self.root,{'state':'WAIT_MODEL_BACKOFF','model_health':{'code':'MODEL_QUOTA','next_probe_at':101800}},self.now)
  b=follow_up(self.root,{'state':'WAIT_MODEL_BACKOFF'},self.now+100)
  issue=next(x for x in b['issues'] if x['key']=='candidate:a')
  self.assertEqual(issue['first_seen'],self.now);self.assertEqual(issue['last_progress'],self.now)
  self.assertFalse(issue['resolved']);self.assertIn('MODEL_QUOTA',str(a['issues']))
 def test_stage_progress_resets_deadline_and_retains_age(self):
  self.delivery();follow_up(self.root,{},self.now)
  p=self.root/'30_runs/delivery_watch/latest.json';d=json.loads(p.read_text());d['all_assessed'][0]['stage']='VERIFY';p.write_text(json.dumps(d))
  b=follow_up(self.root,{},self.now+50);i=next(x for x in b['issues'] if x['key']=='candidate:a')
  self.assertEqual(i['first_seen'],self.now);self.assertEqual(i['last_progress'],self.now+50)
 def test_stale_report_cannot_close_or_dispatch_candidate(self):
  self.delivery();follow_up(self.root,{},self.now)
  b=follow_up(self.root,{},self.now+1000)
  self.assertIn('delivery:stale',[i['key'] for i in b['issues'] if not i['resolved']])
  self.assertEqual(delivery_priorities(self.root,self.now+1000),[])
  self.assertFalse(next(i for i in b['issues'] if i['key']=='candidate:a')['resolved'])
 def test_missing_candidate_is_not_success(self):
  self.delivery();follow_up(self.root,{},self.now)
  self.delivery(all_assessed=[])
  b=follow_up(self.root,{},self.now+10)
  self.assertFalse(next(i for i in b['issues'] if i['key']=='candidate:a')['resolved'])
 def test_priority_has_bounded_lease_and_excludes_red(self):
  self.delivery(all_assessed=[{'alpha':'red','stage':'PC','color':'RED'},{'alpha':'a','stage':'PC','color':None}])
  follow_up(self.root,{},self.now)
  self.assertEqual(delivery_priorities(self.root,self.now),['a'])
  self.assertEqual(delivery_priorities(self.root,self.now+1000),[])
 def test_repeated_retry_does_not_extend_progress_deadline(self):
  self.delivery();follow_up(self.root,{},self.now)
  p=self.root/'30_runs/delivery_watch/recovery.json';p.write_text(json.dumps({'pc:a':{'next_at':self.now+10000,'attempts':7}}))
  self.delivery();b=follow_up(self.root,{},self.now+100)
  i=next(i for i in b['issues'] if i['key']=='candidate:a')
  self.assertEqual(i['deadline'],self.now+2700)
  self.assertEqual(delivery_priorities(self.root,self.now+100),[])

 def test_nonempty_but_theme_blocked_queue_is_not_healthy(self):
  self.delivery(health=[{'plan':'hkg_d1_theme','watchdog_ok':True,'inflight_jobs':0,'pending':47}])
  p=self.root/'30_runs/smart_hkg_d1_theme/progress.json';p.parent.mkdir(parents=True)
  p.write_text(json.dumps({'updated':'1970-01-02T03:46:40+00:00','pending':47,'postable':0,'inflight_jobs':0,'quota_left':100,'dataset_supply':{'status':'WAIT_METADATA','error_type':'ModuleNotFoundError'}}))
  d=follow_up(self.root,{'target_plan':'hkg_d1_opt'},self.now)
  i=next(x for x in d['issues'] if x['key']=='supply:hkg_d1_theme')
  self.assertEqual(i['stage'],'BLOCKED_QUEUE');self.assertFalse(i['resolved'])
