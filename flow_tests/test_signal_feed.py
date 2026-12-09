import copy,json,tempfile,unittest
from pathlib import Path
from research_flow.store import Store,encode
from research_flow.knowledge import sync
from tools.jobkey import job_key

class SignalFeedTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp(prefix='signal-feed-'));self.s=Store(self.root/'flow.sqlite',self.root)
  self.addCleanup(self.s.con.close);sync(self.s,[])
  self.settings={'region':'USA','universe':'TOP3000','delay':1,'decay':4,'neutralization':'SUBINDUSTRY','truncation':.08,'simulationMode':'FULL','instrumentType':'EQUITY'}
 def seed(self,n=1,family='open-family',**changes):
  j={'job':str(n),'family':family,'settings':dict(self.settings),'case':{'dataset':'ds','expr':f'group_rank(ts_mean(score,{n+5}),subindustry)'}}
  j.update(changes.pop('job_changes',{}));j['jobkey']=job_key(j['case']['expr'],j['settings'])
  r={'job':j['job'],'jobkey':j['jobkey'],'status':'OK','alpha':f'a{n}','mode':'FULL','sharpe':1.5,'fitness':1.0,'ts':'2026-12-05T08:00:00+08:00'};r.update(changes)
  self.s.con.execute('INSERT INTO history_jobs VALUES(?,?,?,?)',('p',j['jobkey'],j['job'],encode(j)))
  self.s.con.execute('INSERT INTO history_results VALUES(?,?,?,?)',('p',str(n),encode(r),'results:'+str(n)));self.s.con.commit()
  return j,r
 def run_feed(self,**kw):
  from research_flow.signal_feed import sync_signals
  kw.setdefault('now',1796428800)  # 2026-12-05 08:00 Asia/Shanghai
  return sync_signals(self.s,['p'],**kw)
 def test_open_nonterminal_signal_creates_evidence(self):
  self.seed();self.assertEqual(self.run_feed()['created'],1)
  t=self.s.tasks()[0];self.assertEqual(t['key'],'signal-feed:p:open-family')
  from research_flow.sources import read_source
  record,error=read_source(self.s,t);self.assertIsNone(error)
  self.assertEqual(record['base']['status'],'OK');self.assertEqual(record['base']['mode'],'FULL')
  self.assertEqual(record['field'],'score');self.assertEqual(record['base']['expr'],'group_rank(ts_mean(score,6),subindustry)')
 def test_hkg_signal_preserves_region_and_direction(self):
  self.settings.update(region='HKG',universe='TOP800');self.seed()
  self.assertEqual(self.run_feed()['created'],1)
  task=self.s.tasks()[0];self.assertEqual(task['payload']['settings']['region'],'HKG')
  self.assertEqual(task['direction'],'HKG/TOP800/1/ds/score')
 def test_family_best_and_idempotent(self):
  self.seed();self.seed(2,fitness=1.3);self.run_feed();self.run_feed()
  self.assertEqual(len(self.s.tasks()),1)
  from research_flow.sources import read_source
  self.assertEqual(read_source(self.s,self.s.tasks()[0])[0]['base']['alpha'],'a2')
 def test_running_immutable_and_queued_improves(self):
  self.seed();self.run_feed();self.seed(2,fitness=1.3);self.assertEqual(self.run_feed()['updated'],1)
  task=self.s.tasks()[0];self.s.claim('worker',task_id=task['id']);before=self.s.task(task['id'])
  self.seed(3,fitness=1.5);self.run_feed();self.assertEqual(self.s.task(task['id']),before)
 def test_invalid_or_excluded_never_admitted(self):
  cases=[{'status':'REUSED'},{'mode':'QUICK'},{'jobkey':'wrong'},{'sharpe':9},{'job_changes':{'settings':{k:v for k,v in self.settings.items() if k!='decay'}}}]
  for n,change in enumerate(cases,1):self.seed(n,family=str(n),**change)
  self.seed(6,family='red');self.seed(7,family='reject')
  p=self.root/'30_runs/user_marks';p.mkdir(parents=True)
  (p/'state.json').write_text(encode({'items':{'a6':{'color':'RED','at':1}}}))
  (p/'rejections.json').write_text(encode({'items':{'a7':{'reason':'no'}}}))
  self.assertEqual(self.run_feed()['created'],0)
 def test_new_limit_and_rejection_does_not_ban_field(self):
  for n in range(1,4):self.seed(n,family=str(n))
  self.assertEqual(self.run_feed(max_new=1)['created'],1)
  self.assertEqual(self.run_feed(max_new=1)['created'],1)
 def test_dataset_required_and_two_fields_need_metadata(self):
  self.seed(1,job_changes={'case':{'expr':'rank(score)'}})
  self.seed(2,job_changes={'case':{'dataset':'ds','expr':'rank(score+other)'}})
  self.seed(3,job_changes={'case':{'dataset':'ds','expr':'rank(score+other)','metadata':{'score':{'id':'score','dataset':{'id':'ds'}},'other':{'id':'other','dataset':{'id':'ds'}}}}})
  self.assertEqual(self.run_feed()['created'],1)
 def test_recomputed_key_and_plan_prevent_false_match(self):
  j,r=self.seed()
  j['case']['expr']='rank(forged)'
  self.s.con.execute('UPDATE history_jobs SET body=?',(encode(j),));self.s.con.commit()
  self.assertEqual(self.run_feed()['created'],0)
 def test_cached_red_excludes_only_alpha_not_shared_field(self):
  self.seed();self.seed(2,family='other')
  p=self.root/'30_runs/delivery_watch';p.mkdir(parents=True)
  (p/'live_cache.json').write_text(encode({'a1':{'at':1,'detail':{'color':'RED'}}}))
  self.assertEqual(self.run_feed()['created'],1)
  self.assertEqual(self.s.tasks()[0]['payload']['family'],'other')
 def test_approved_and_previously_started_queued_are_immutable(self):
  self.seed();self.run_feed();before=self.s.tasks()[0]['payload']
  self.s.con.execute("UPDATE tasks SET state='APPROVED'");self.s.con.commit()
  self.seed(2,fitness=1.4);self.run_feed();self.assertEqual(self.s.tasks()[0]['payload'],before)
  self.s.con.execute("UPDATE tasks SET state='QUEUED',attempts=1");self.s.con.commit()
  self.run_feed();self.assertEqual(self.s.tasks()[0]['payload'],before)
 def test_missing_family_groups_dataset_field_and_zero_budget(self):
  self.seed(1,family=None);self.seed(2,family=None,fitness=1.2)
  self.assertEqual(self.run_feed(max_new=0)['created'],0)
  self.assertEqual(self.run_feed()['created'],1)
  self.assertEqual(self.s.tasks()[0]['key'],'signal-feed:p:ds:score')

 def test_recent_window_rejects_old_future_and_unknown_timestamps(self):
  self.seed(1,ts='2026-12-04T08:00:00+08:00',family='old')
  self.seed(2,ts='2026-12-06T08:00:00+08:00',family='future')
  self.seed(3,ts=None,family='unknown');self.seed(4,ts='bad',family='bad')
  self.seed(5,family='recent')
  self.assertEqual(self.run_feed()['created'],1)
 def test_terminal_handoff_snapshot_prevents_duplicate_family(self):
  from research_flow.knowledge import _snapshot
  self.seed();eid=_snapshot(self.s,'handoff',{'family':'open-family'})
  self.s.add_task('handoff:p:open-family:'+eid,'depth','ds/score',{'plan':'p','source_evidence':eid})
  self.assertEqual(self.run_feed()['created'],0)
  self.assertEqual(len(self.s.tasks()),1)
 def test_dispatched_native_family_prevents_duplicate(self):
  self.seed();tid=self.s.add_task('native','depth','ds/score',{'plan':'p','family':'open-family'})
  self.s.con.execute('CREATE TABLE bridge_task_sources(source INTEGER PRIMARY KEY,task INTEGER)')
  self.s.con.execute('INSERT INTO bridge_task_sources VALUES(?,?)',(tid,99));self.s.con.commit()
  self.assertEqual(self.run_feed()['created'],0)
 def test_native_queued_upgrade_preserves_payload(self):
  from research_flow.knowledge import _snapshot
  j,r=self.seed();record={'plan':'p','family':'open-family','dataset':'ds','field':'score','settings':self.settings,'base':dict(r,expr=j['case']['expr'],settings=self.settings)}
  eid=_snapshot(self.s,'native',record)
  tid=self.s.add_task('native','depth','USA/TOP3000/1/ds/score',{'plan':'p','family':'open-family','source_evidence':eid,'extra':'keep','source_lineage':'original'})
  self.seed(2,fitness=1.4);self.assertEqual(self.run_feed()['updated'],1)
  t=self.s.task(tid);self.assertEqual(t['payload']['extra'],'keep');self.assertEqual(t['payload']['source_lineage'],'original')
  self.assertEqual(len(self.s.tasks()),1)
 def test_terminal_stronger_new_job_gets_bounded_successor(self):
  self.seed();self.run_feed();self.s.con.execute("UPDATE tasks SET state='REJECTED'");self.s.con.commit()
  self.seed(2,fitness=1.4)
  self.assertEqual(self.run_feed(max_new=0)['created'],0)
  self.assertEqual(self.run_feed(max_new=1)['created'],1)
  self.assertEqual(self.run_feed()['created'],0)
  self.assertEqual(len(self.s.tasks()),2)
  self.assertTrue(self.s.tasks()[1]['key'].endswith(job_key('group_rank(ts_mean(score,7),subindustry)',self.settings)))
 def test_terminal_same_key_is_not_repeated_and_new_settings_get_own_baseline(self):
  self.seed();self.run_feed();self.s.con.execute("UPDATE tasks SET state='BLOCKED'");self.s.con.commit()
  self.assertEqual(self.run_feed()['created'],0)
  settings=dict(self.settings,decay=8)
  self.seed(2,fitness=1.5,job_changes={'settings':settings})
  self.assertEqual(self.run_feed()['created'],1)
  self.assertEqual(self.s.tasks()[0]['payload']['settings']['decay'],4)
  self.assertEqual(self.s.tasks()[1]['payload']['settings']['decay'],8)
 def test_native_running_and_cooling_prevent_concurrency(self):
  self.seed();self.run_feed();self.s.con.execute("UPDATE tasks SET state='REJECTED'")
  self.s.con.execute('UPDATE directions SET cool_until=?',(1796428900,));self.s.con.commit()
  self.seed(2,fitness=1.5);self.assertEqual(self.run_feed()['created'],0)
 def test_native_running_stronger_new_job_does_not_spawn(self):
  from research_flow.knowledge import _snapshot
  j,r=self.seed();eid=_snapshot(self.s,'native',{'plan':'p','family':'open-family','dataset':'ds','field':'score','settings':self.settings,'base':dict(r,expr=j['case']['expr'],settings=self.settings)})
  tid=self.s.add_task('native','depth','USA/TOP3000/1/ds/score',{'plan':'p','family':'open-family','source_evidence':eid})
  self.s.claim('worker',task_id=tid);before=self.s.task(tid)
  self.seed(2,fitness=1.4);self.assertEqual(self.run_feed()['created'],0);self.assertEqual(self.s.task(tid),before)
 def test_successor_keeps_lineage_and_review_cooldown(self):
  self.seed();self.run_feed();task=self.s.tasks()[0]
  payload=dict(task['payload'],source_lineage='original-review-lineage')
  self.s.con.execute("UPDATE tasks SET state='REJECTED',payload=?",(encode(payload),))
  self.s.con.execute('CREATE TABLE source_review_health(lineage TEXT PRIMARY KEY,direction TEXT,rejections INTEGER,cool_until REAL)')
  self.s.con.execute('INSERT INTO source_review_health VALUES(?,?,?,?)',('original-review-lineage',task['direction'],2,1796428900));self.s.con.commit()
  self.seed(2,fitness=1.4);self.assertEqual(self.run_feed()['created'],0)
  self.assertEqual(self.run_feed(now=1796429000)['created'],1)
  self.assertEqual(self.s.tasks()[1]['payload']['source_lineage'],'original-review-lineage')
  self.assertEqual(self.s.tasks()[1]['direction'],task['direction'])
 def handoff_tables(self):
  self.s.con.executescript('CREATE TABLE simulation_handoffs(id TEXT PRIMARY KEY,task INTEGER,target_plan TEXT,state TEXT); CREATE TABLE bridge_feedback(handoff TEXT PRIMARY KEY,evidence TEXT,task INTEGER,created REAL);')
 def test_approved_completed_handoff_allows_new_strong_successor(self):
  self.seed();self.run_feed();tid=self.s.tasks()[0]['id'];self.handoff_tables()
  self.s.con.execute("UPDATE tasks SET state='APPROVED'")
  self.s.con.execute("INSERT INTO simulation_handoffs VALUES('h',?,'p','COMPLETED')",(tid,));self.s.con.commit()
  self.seed(2,fitness=1.4);self.assertEqual(self.run_feed()['created'],1)
 def test_dispatched_approved_reused_target_allows_successor(self):
  self.seed();self.run_feed();source=self.s.tasks()[0]['id'];self.handoff_tables()
  target=self.s.add_task('target','depth','ds/score',{})
  self.s.con.execute("UPDATE tasks SET state='APPROVED' WHERE id=?",(target,))
  self.s.con.execute('CREATE TABLE bridge_task_sources(source INTEGER PRIMARY KEY,task INTEGER)')
  self.s.con.execute('INSERT INTO bridge_task_sources VALUES(?,?)',(source,target))
  self.s.con.execute("INSERT INTO simulation_handoffs VALUES('h',?,'p','REUSED')",(target,));self.s.con.commit()
  self.seed(2,fitness=1.4);self.assertEqual(self.run_feed()['created'],1)
 def test_completed_handoff_active_feedback_child_blocks_successor(self):
  self.seed();self.run_feed();tid=self.s.tasks()[0]['id'];self.handoff_tables()
  self.s.con.execute("UPDATE tasks SET state='APPROVED'")
  self.s.con.execute("INSERT INTO simulation_handoffs VALUES('h',?,'p','COMPLETED')",(tid,))
  child=self.s.add_task('bridge-feedback:h','depth','ds/score',{})
  self.s.con.execute("INSERT INTO bridge_feedback VALUES('h','e',?,0)",(child,));self.s.con.commit()
  self.seed(2,fitness=1.4);self.assertEqual(self.run_feed()['created'],0)
  self.s.con.execute("UPDATE tasks SET state='RUNNING' WHERE id=?",(child,));self.s.con.commit()
  self.assertEqual(self.run_feed()['created'],0)

 def test_unadmitted_cross_dataset_native_does_not_block_single_field_successor(self):
  from research_flow.knowledge import _snapshot
  self.seed();self.run_feed();self.s.con.execute("UPDATE tasks SET state='REJECTED'");self.s.con.commit()
  record={'plan':'p','family':'open-family','dataset':'ds','field':'score','settings':self.settings,
          'base':{'expr':'rank(score+assets)','settings':self.settings,'status':'OK','alpha':'bad','sharpe':2,'fitness':2,'mode':'FULL'}}
  eid=_snapshot(self.s,'unadmitted-native',record)
  self.s.add_task('native-extra-field','depth','ds/score',{'plan':'p','family':'open-family','source_evidence':eid})
  self.seed(2,fitness=1.4);self.assertEqual(self.run_feed()['created'],1)
 def test_changed_region_is_not_a_settings_successor(self):
  self.seed();self.run_feed();self.s.con.execute("UPDATE tasks SET state='REJECTED'");self.s.con.commit()
  self.seed(2,fitness=1.5,job_changes={'settings':dict(self.settings,region='HKG',universe='TOP800')})
  self.assertEqual(self.run_feed()['created'],0)
 def test_measured_cap_bucket_does_not_discard_primary_signal_before_execution_verification(self):
  self.seed(1,job_changes={'case':{'dataset':'ds','expr':"group_neutralize(rank(score),bucket(rank(cap),range='0.1,1,0.1'))"}})
  self.assertEqual(self.run_feed()['created'],1)
 def test_cap_in_actual_signal_is_not_exempted_as_group_dependency(self):
  self.seed(1,job_changes={'case':{'dataset':'ds','expr':"group_neutralize(rank(score+cap),bucket(rank(cap),range='0.1,1,0.1'))"}})
  self.assertEqual(self.run_feed()['created'],0)
