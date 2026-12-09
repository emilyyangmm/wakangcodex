import json,time,unittest
from unittest.mock import patch
import test_bridge as Fixtures
Platform=Fixtures.Platform
Reviewer=Fixtures.Reviewer
from research_flow.autopilot import Coordinator
from research_flow.store import encode
class AutopilotTests(unittest.TestCase):
 setUp=Fixtures.BridgeTests.setUp
 proposal=Fixtures.BridgeTests.proposal
 def coordinator(self):return Coordinator(self.s,{'enabled':True,'target_plan':'opt'},Platform(),Reviewer(),clock=lambda:self.now)
 def test_continuous_research_does_not_stop_at_old_round_cap(self):
  c=self.coordinator();c.config['continuous_research']=True;c._selection_wait='WAIT_RESEARCH_SOURCE'
  (self.root/'30_runs/smart_opt/watchdog_heartbeat.json').write_text(encode({'ts':self.now}))
  with self.s.con:
   self.s.con.execute("UPDATE tasks SET state='BLOCKED' WHERE id=?",(self.tid,))
   for _ in range(24):self.s.con.execute("INSERT INTO autonomous_research(task,day,started,state) VALUES(?,?,?,'REJECTED')",(self.tid,c.bridge.quota_day(),self.now))
  with patch('research_flow.autopilot.sync',return_value={}),patch.object(c,'_select_research_task',return_value=None) as select:
   r=c.tick()
  select.assert_called_once();self.assertEqual(r['state'],'WAIT_RESEARCH_SOURCE')
 def test_continuous_mode_keeps_actual_paid_budget_guard(self):
  c=self.coordinator();c.config['continuous_research']=True;c.bridge.config=c.config
  path=self.root/'30_runs/smart_opt/state.json';state=json.loads(path.read_text());state['counters']['paid'][c.bridge.quota_day()]=400;path.write_text(encode(state))
  manifest=c.bridge.prepare(self.tid)
  from research_flow.bridge import Blocked
  with self.assertRaises(Blocked) as caught:c.bridge._budget(manifest)
  self.assertEqual(caught.exception.code,'WAIT_BUDGET')
 def test_context_retry_is_bounded_and_retains_source(self):
  c=self.coordinator();child=c._ensure_context_retry(self.tid)
  self.assertEqual(c._ensure_context_retry(self.tid),child)
  self.assertIsNone(c._ensure_context_retry(child))
  self.assertEqual(self.s.task(child)['payload']['source_evidence'],self.s.task(self.tid)['payload']['source_evidence'])
 def test_optional_learning_failure_does_not_stop_reconciliation(self):
  import sqlite3
  c=self.coordinator()
  (self.root/'30_runs/smart_opt/watchdog_heartbeat.json').write_text(encode({'ts':self.now}))
  with patch('research_flow.evolution.Evolution',side_effect=sqlite3.OperationalError('optional table')),patch('research_flow.autopilot.sync',return_value={}):
   r=c.tick(research=False)
  self.assertIn(r['state'],('RECONCILED','QUEUED'));self.assertEqual(r['evolution']['status'],'WAIT_LOCAL_EVIDENCE')
 def test_orphan_running_gets_fresh_task(self):
  c=self.coordinator();tid=self.proposal('orphan')
  with self.s.con:
   self.s.con.execute("UPDATE tasks SET state='RUNNING' WHERE id=?",(tid,));self.s.con.execute("INSERT INTO autonomous_research(task,day,started,state) VALUES(?,?,?,'RUNNING')",(tid,c.bridge.quota_day(),self.now))
  c._recover_research();self.assertEqual(self.s.task(tid)['state'],'BLOCKED')
  self.assertEqual(self.s.con.execute("SELECT count(*) FROM tasks WHERE key=?",('autopilot-recovery:'+str(tid),)).fetchone()[0],1)
  c._recover_research();self.assertEqual(self.s.con.execute("SELECT count(*) FROM tasks WHERE key LIKE 'autopilot-recovery:%'").fetchone()[0],1)
 def test_orphan_review_pending_gets_new_independent_round(self):
  c=self.coordinator()
  with self.s.con:
   self.s.con.execute("UPDATE tasks SET state='REVIEW_PENDING' WHERE id=?",(self.tid,));self.s.con.execute("INSERT INTO autonomous_research(task,day,started,state) VALUES(?,?,?,'RUNNING')",(self.tid,c.bridge.quota_day(),self.now))
  c._recover_research();self.assertEqual(self.s.task(self.tid)['state'],'BLOCKED')
 def test_approval_without_round_proof_is_not_promoted(self):
  c=self.coordinator();p=next((self.root/'30_runs/research_flow/rounds').glob('*/round.json'));p.write_text('{}')
  with self.s.con:self.s.con.execute("INSERT INTO autonomous_research(task,day,started,state) VALUES(?,?,?,'RUNNING')",(self.tid,c.bridge.quota_day(),self.now))
  c._recover_research();self.assertEqual(self.s.task(self.tid)['state'],'APPROVED');self.assertEqual(c._next_task(),self.s.con.execute("SELECT id FROM tasks WHERE key=?",('autopilot-recovery:'+str(self.tid),)).fetchone()[0])
 def test_no_paid_budget_does_not_start_model(self):
  c=self.coordinator();p=self.root/'30_runs/smart_opt/state.json';d=json.loads(p.read_text());d['counters']['paid'][c.bridge.quota_day()]=400;p.write_text(encode(d))
  self.assertEqual(c._research_budget(self.tid),'WAIT_BUDGET')
 def test_unconsumed_outbox_blocks_new_research(self):
  c=self.coordinator();c.bridge.forum_compare=self.bridge.forum_compare;c.bridge.publish(self.tid);c.config['max_pending']=2;c.bridge.config=c.config
  self.assertEqual(c._research_budget(self.tid),'WAIT_QUEUE')
 def test_interrupted_record_compensates_missing_recovery_child(self):
  c=self.coordinator()
  with self.s.con:
   self.s.con.execute("UPDATE tasks SET state='BLOCKED' WHERE id=?",(self.tid,));self.s.con.execute("INSERT INTO autonomous_research(task,day,started,state) VALUES(?,?,?,'INTERRUPTED')",(self.tid,c.bridge.quota_day(),self.now))
  c._recover_research();self.assertEqual(self.s.con.execute("SELECT count(*) FROM tasks WHERE key=?",('autopilot-recovery:'+str(self.tid),)).fetchone()[0],1)
 def test_prepared_own_reservation_does_not_prevent_recovery(self):
  c=self.coordinator();c.bridge.forum_compare=self.bridge.forum_compare;c.config['max_pending']=2;c.bridge.config=c.config
  m=c.bridge.prepare(self.tid);c.bridge._save(self.tid,'PREPARED',m)
  (self.root/'30_runs/smart_opt/watchdog_heartbeat.json').write_text(encode({'ts':self.now}))
  with patch('research_flow.autopilot.sync',return_value={}),patch('research_flow.autopilot.run_round') as model:
   out=c.tick();model.assert_not_called()
  self.assertEqual(out['state'],'QUEUED')
 def test_prepared_is_selected_before_limit_when_busy(self):
  c=self.coordinator();c.bridge.forum_compare=self.bridge.forum_compare;c.config['max_pending']=2;c.bridge.config=c.config
  for n in range(3):self.proposal('older'+str(n),'ts_delta(f,'+str(n+6)+')')
  tid=self.proposal('prepared-later','ts_delta(f,15)');m=c.bridge.prepare(tid);c.bridge._save(tid,'PREPARED',m)
  (self.root/'30_runs/smart_opt/watchdog_heartbeat.json').write_text(encode({'ts':self.now}))
  with patch('research_flow.autopilot.sync',return_value={}):out=c.tick(research=False)
  self.assertEqual(out['state'],'QUEUED');self.assertEqual(c.bridge.handoff(tid)['state'],'QUEUED')
 def test_six_slot_trial_allows_bounded_24_research_rounds(self):
  c=Coordinator(self.s,{'enabled':True,'target_plan':'opt','max_daily_research':24},Platform(),Reviewer(),clock=lambda:self.now)
  self.assertEqual(c.config['max_daily_research'],24)
  with self.assertRaises(ValueError):Coordinator(self.s,{'enabled':True,'target_plan':'opt','max_daily_research':25},Platform(),Reviewer())
 def test_transport_failure_opens_persistent_backoff(self):
  from research_flow.model import ModelError
  c=self.coordinator();c._model_failure(ModelError('safe error',code='MODEL_NETWORK',retryable=True))
  self.assertGreater(c._model_health()['next_probe_at'],self.now)
  reopened=self.coordinator();self.assertEqual(reopened._model_health()['code'],'MODEL_NETWORK')
 def test_transport_failures_do_not_exhaust_valid_research_budget(self):
  c=self.coordinator()
  with self.s.con:
   for i in range(24):self.s.con.execute('INSERT INTO autonomous_research(task,day,started,state) VALUES(?,?,?,?)',(self.tid,c.bridge.quota_day(),self.now,'BLOCKED_ModelError'))
  self.assertEqual(c._valid_research_count(),0)
 def test_backoff_prevents_new_model_work(self):
  from research_flow.model import ModelError
  c=self.coordinator();c._model_failure(ModelError('safe error',code='MODEL_NETWORK',retryable=True))
  (self.root/'30_runs/smart_opt/watchdog_heartbeat.json').write_text(encode({'ts':self.now}))
  with patch('research_flow.autopilot.run_round') as model:
   out=c.tick();model.assert_not_called()
  self.assertEqual(out['state'],'WAIT_MODEL_BACKOFF')
 def test_model_backoff_does_not_stop_local_signal_sync_or_follow_up(self):
  from research_flow.model import ModelError
  c=self.coordinator();c._model_failure(ModelError('quota',code='MODEL_QUOTA',retryable=True))
  (self.root/'30_runs/smart_opt/watchdog_heartbeat.json').write_text(encode({'ts':self.now}))
  with patch('research_flow.autopilot.sync',return_value={}) as sync,patch('research_flow.signal_feed.sync_signals',return_value={'new':1}) as signals,patch('research_flow.autopilot.run_round') as model:
   out=c.tick();model.assert_not_called();sync.assert_called_once();signals.assert_called_once()
  self.assertEqual(out['state'],'WAIT_MODEL_BACKOFF');self.assertIn('supervision',out)
  self.assertTrue((self.root/'30_runs/research_flow/supervision/latest.json').exists())
 def test_configured_source_plans_used_during_model_backoff(self):
  from research_flow.model import ModelError
  c=self.coordinator();c.config['source_plans']=['hkg_d1_theme','opt'];c._model_failure(ModelError('quota',code='MODEL_QUOTA',retryable=True))
  (self.root/'30_runs/smart_opt/watchdog_heartbeat.json').write_text(encode({'ts':self.now}))
  with patch('research_flow.autopilot.sync',return_value={}) as sync,patch('research_flow.signal_feed.sync_signals',return_value={}) as signals:
   c.tick()
  self.assertEqual(sync.call_args.args[1],['hkg_d1_theme','opt']);self.assertEqual(signals.call_args.args[1],['hkg_d1_theme','opt'])
 def test_execution_failure_backoff_is_not_bypassed_in_same_tick(self):
  from research_flow.model import ModelError
  c=self.coordinator();(self.root/'30_runs/smart_opt/watchdog_heartbeat.json').write_text(encode({'ts':self.now}))
  c.bridge.publish=lambda tid:(_ for _ in ()).throw(ModelError('network',code='MODEL_NETWORK',retryable=True))
  with patch('research_flow.autopilot.sync',return_value={}),patch('research_flow.autopilot.run_round') as model:
   out=c.tick();model.assert_not_called()
  self.assertEqual(out['state'],'WAIT_MODEL_BACKOFF')
 def test_execution_format_error_stops_after_two_attempts(self):
  from research_flow.model import ModelError
  c=self.coordinator();calls=[]
  def bad(tid):calls.append(tid);raise ModelError('invalid JSON')
  c.bridge.publish=bad
  c._attempt(self.tid);self.now+=61;c._attempt(self.tid);self.now+=61;c._attempt(self.tid)
  self.assertEqual(len(calls),2)
  self.assertEqual(self.s.con.execute('SELECT code FROM bridge_attempts WHERE task=?',(self.tid,)).fetchone()[0],'MODEL_OUTPUT_TERMINAL')
 def test_transport_retry_child_recovered_after_interruption(self):
  c=self.coordinator()
  with self.s.con:
   self.s.con.execute("UPDATE tasks SET state='BLOCKED' WHERE id=?",(self.tid,));self.s.con.execute("INSERT INTO autonomous_research(task,day,started,state) VALUES(?,?,?,'MODEL_TRANSPORT_MODEL_NETWORK')",(self.tid,c.bridge.quota_day(),self.now))
  c._recover_research();c._recover_research()
  self.assertEqual(self.s.con.execute("SELECT count(*) FROM tasks WHERE key=?",('model-transport-retry:'+str(self.tid),)).fetchone()[0],1)
if __name__=='__main__':unittest.main()

class CompilerRecoveryTests(unittest.TestCase):
 setUp=Fixtures.BridgeTests.setUp
 proposal=Fixtures.BridgeTests.proposal
 def blocked(self,reason='proposal object required'):
  task=self.s.task(self.tid);source=self.root/'recover-source.json';source.write_text(encode({'dataset':'ds','field':'f','settings':self.settings,'base':{'alpha':'a','expr':'rank(f)','mode':'FULL','status':'OK','sharpe':1.8,'fitness':.9}}));eid=self.s.add_evidence(source)
  with self.s.con:
   self.s.con.execute("update tasks set state='BLOCKED',payload=? where id=?",(encode(dict(task['payload'],source_evidence=eid)),self.tid));self.s.event(self.tid,'live_round_blocked',{'reason':reason})
 def test_format_failures_get_one_bounded_retry_not_an_economic_death(self):
  self.blocked();c=Coordinator(self.s,{'enabled':True,'target_plan':'opt'},Platform(),Reviewer(),clock=lambda:self.now)
  self.assertTrue(hasattr(c,'_recover_compiler_sources'))
  first=c._recover_compiler_sources();second=c._recover_compiler_sources();self.assertEqual(len(first),1);self.assertEqual(second,[])
  child=self.s.task(first[0]);self.assertEqual(child['state'],'QUEUED');self.assertEqual(child['payload']['compiler_retry_of'],self.tid)
 def test_other_plan_recoveries_do_not_block_this_plan(self):
  self.blocked();parent=self.s.task(self.tid)
  for n in range(2):self.s.add_task('foreign-recovery-'+str(n),'depth',parent['direction'],dict(parent['payload'],compiler_recovery_version='typed-axis-shape-v1',bridge_target_plan='other'))
  c=Coordinator(self.s,{'enabled':True,'target_plan':'opt'},Platform(),Reviewer(),clock=lambda:self.now)
  self.assertEqual(len(c._recover_compiler_sources()),1)
 def test_recovery_does_not_retarget_a_different_region(self):
  self.blocked();c=Coordinator(self.s,{'enabled':True,'target_plan':'opt','region':'HKG'},Platform(),Reviewer(),clock=lambda:self.now)
  self.assertEqual(c._recover_compiler_sources(),[])
 def test_missing_axis_format_gets_bounded_recovery(self):
  self.blocked("missing repair axis is ambiguous; cannot infer");c=Coordinator(self.s,{"enabled":True,"target_plan":"opt"},Platform(),Reviewer(),clock=lambda:self.now)
  self.assertEqual(len(c._recover_compiler_sources()),1);self.assertEqual(c._recover_compiler_sources(),[])
 def test_semantic_or_unknown_failures_are_not_automatically_retried(self):
  self.blocked('economic hypothesis contradicted by observed results');c=Coordinator(self.s,{'enabled':True,'target_plan':'opt'},Platform(),Reviewer(),clock=lambda:self.now)
  self.assertTrue(hasattr(c,'_recover_compiler_sources'));self.assertEqual(c._recover_compiler_sources(),[])

class SharedThemeAdmissionTests(unittest.TestCase):
 setUp=Fixtures.BridgeTests.setUp
 proposal=Fixtures.BridgeTests.proposal
 coordinator=AutopilotTests.coordinator
 def test_theme_negative_is_shared_by_field_scope_and_expires(self):
  from tools.theme_catalog import save_catalog
  st={'region':'HKG','universe':'TOP800','delay':1,'instrumentType':'EQUITY'}
  save_catalog(self.root,st,{'at':self.now,'theme':{'id':'A'},'fields':{}})
  c=self.coordinator();calls=[];c.bridge.platform.theme_field=lambda field,settings:(calls.append((field,settings['universe'])) or False)
  self.assertEqual(c._theme_admission('f',st,True),('WAIT_THEME_FIELD',True))
  self.assertEqual(c._theme_admission('f',st,True),('WAIT_THEME_FIELD',False))
  self.assertEqual(len(calls),1)
  self.assertEqual(c._theme_admission('other',st,False),('WAIT_THEME_METADATA_BUDGET',False))
  self.now+=3601
  self.assertEqual(c._theme_admission('f',st,True),('WAIT_THEME_FIELD',True))
  save_catalog(self.root,st,{'at':self.now,'theme':{'id':'B'},'fields':{}})
  self.assertEqual(c._theme_admission('f',st,True),('WAIT_THEME_FIELD',True))
  self.assertEqual(len(calls),3)
 def test_theme_probe_error_is_not_cached_as_ineligibility(self):
  from tools.theme_catalog import save_catalog
  st={'region':'HKG','universe':'TOP800','delay':1,'instrumentType':'EQUITY'}
  save_catalog(self.root,st,{'at':self.now,'theme':{'id':'A'},'fields':{}})
  c=self.coordinator();calls=[]
  def fail(*args):calls.append(1);raise OSError('temporary')
  c.bridge.platform.theme_field=fail
  self.assertEqual(c._theme_admission('f',st,True),('WAIT_THEME_METADATA',True))
  self.assertEqual(c._theme_admission('f',st,True),('WAIT_THEME_METADATA',False))
  self.now+=301;c._theme_admission('f',st,True);self.assertEqual(len(calls),2)

class TransportHealthyRecoveryTests(unittest.TestCase):
 setUp=Fixtures.BridgeTests.setUp
 proposal=Fixtures.BridgeTests.proposal
 coordinator=AutopilotTests.coordinator
 def test_exhausted_technical_retry_recovers_once_after_real_healthy_signal(self):
  c=self.coordinator();t=self.s.task(self.tid)
  with self.s.con:
   self.s.con.execute("UPDATE tasks SET state='BLOCKED',payload=? WHERE id=?",(encode(dict(t['payload'],transport_retries=2)),self.tid))
   self.s.event(self.tid,'autopilot_model_error',{'code':'MODEL_WORKER_EXIT'},now=self.now-20)
  self.assertIsNone(c._ensure_transport_retry(self.tid))
  c._model_success();child=c._ensure_transport_retry(self.tid)
  self.assertIsNotNone(child);self.assertEqual(c._ensure_transport_retry(self.tid),child)
  t=self.s.task(child)
  with self.s.con:self.s.con.execute("UPDATE tasks SET payload=? WHERE id=?",(encode(dict(t['payload'],transport_retries=2)),child))
  self.assertIsNone(c._ensure_transport_retry(child))

class PreferredCandidateSelectionTests(unittest.TestCase):
 setUp=Fixtures.BridgeTests.setUp
 proposal=Fixtures.BridgeTests.proposal
 coordinator=AutopilotTests.coordinator
 def test_stale_wait_pc_payload_is_recomputed_from_verified_current_evidence(self):
  from research_flow.knowledge import _snapshot
  from research_flow.tuning_policy import BASIC
  base={'alpha':'candidate','expr':'rank(f)','settings':self.settings,'mode':'FULL','status':'OK','sharpe':1.64,'fitness':1.59,'checks':[{'name':n,'result':'PASS'} for n in BASIC]}
  eid=_snapshot(self.s,'preferred-seed',{'dataset':'ds','field':'f','settings':self.settings,'base':base})
  tid=self.s.add_task('preferred','depth','USA/TOP3000/1/ds/f',{'dataset':'ds','field':'f','settings':self.settings,'bridge_target_plan':'opt','tuning_stage':'WAIT_PC','source_evidence':eid})
  c=self.coordinator()
  with patch('research_flow.tuning_context.verified_local_sc',return_value={'value':.63}),patch('research_flow.tuning_context.verified_platform_pc',return_value={'value':.67}):
   self.assertIn(tid,[v[1]['id'] for v in c._research_candidates()])
