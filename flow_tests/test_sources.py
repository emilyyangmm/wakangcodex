import importlib.util,json,time,unittest
from unittest.mock import patch
import test_bridge as Fixtures
from research_flow.autopilot import Coordinator
from research_flow.store import encode


class SourceTests(unittest.TestCase):
 def classify(self,record):
  self.assertIsNotNone(importlib.util.find_spec('research_flow.sources'),'source classification is required')
  from research_flow.sources import classify
  return classify(record)
 def source(self,**changes):
  data={'ts':'2026-12-03T12:00:00+08:00','settings':{'simulationMode':'FULL'},'base':{'alpha':'a','expr':'rank(f)','sharpe':1.5,'fitness':.9,'status':'OK'},'final':{'a':{'fails':['LOW_SUB_UNIVERSE_SHARPE'],'pending':[]},'b':{'fails':['LOW_FITNESS']}}}
  data.update(changes);return data
 def test_only_exact_baseline_alpha_supplies_failure(self):
  out=self.classify(self.source(final={'a':{'fails':[],'pending':['SELF_CORRELATION','PROD_CORRELATION']},'b':{'fails':['LOW_FITNESS']}}))
  self.assertEqual(out['kind'],'CORRELATION_PENDING');self.assertEqual(out['fails'],[])
 def test_full_with_confirmed_quality_fail_is_repair(self):
  out=self.classify(self.source());self.assertEqual(out['kind'],'QUALITY_REPAIR');self.assertEqual(out['fails'],['LOW_SUB_UNIVERSE_SHARPE'])
 def test_missing_full_or_metrics_remains_technical(self):
  self.assertEqual(self.classify(self.source(settings={'simulationMode':'QUICK'}))['kind'],'TECHNICAL_PENDING')
 def test_unknown_checks_are_exploration_not_invented_failure(self):
  self.assertEqual(self.classify(self.source(final={'b':{'fails':['LOW_FITNESS']}}))['kind'],'EXPLORATION')
 def test_user_delivery_gap_is_not_a_platform_failure(self):
  r=self.source(final={'a':{'fails':['DELIVERY_FITNESS'],'pending':[]}})
  out=self.classify(r);self.assertEqual(out['fails'],[]);self.assertTrue(out['user_quality']['needs_amplification'])
 def test_feedback_preserves_actual_platform_failure(self):
  r=self.source(final={},base={'alpha':'a','expr':'rank(f)','mode':'FULL','status':'OK','sharpe':1.8,'fitness':1.2,'checks':[{'name':'LOW_SUB_UNIVERSE_SHARPE','result':'FAIL'}]})
  self.assertEqual(self.classify(r)['fails'],['LOW_SUB_UNIVERSE_SHARPE'])
 def test_malformed_source_is_technical_not_a_scheduler_crash(self):
  self.assertEqual(self.classify(self.source(base=['not a baseline']))['kind'],'TECHNICAL_PENDING')


class SchedulerSourceTests(unittest.TestCase):
 setUp=Fixtures.BridgeTests.setUp
 proposal=Fixtures.BridgeTests.proposal
 def coordinator(self):return Coordinator(self.s,{'enabled':True,'target_plan':'opt'},Fixtures.Platform(),Fixtures.Reviewer(),clock=lambda:self.now)
 def seed(self,key,expr='rank(f)',fails=None,pending=None,stamp='2026-12-03T12:00:00+08:00',dataset='ds'):
  p=self.root/(key+'.json');p.write_text(encode({'ts':stamp,'dataset':dataset,'field':'f','settings':self.settings,'base':{'alpha':key,'expr':expr,'sharpe':1.5,'fitness':.9,'status':'OK'},'final':{key:{'fails':fails or [],'pending':pending or []}}}));eid=self.s.add_evidence(p)
  return self.s.add_task(key,'depth','USA/TOP3000/1/'+dataset+'/f',{'dataset':dataset,'field':'f','settings':self.settings,'source_evidence':eid})
 def test_user_red_is_excluded_blue_and_purple_prioritized(self):
  from research_flow.user_marks import UserMarks
  c=self.coordinator();self.seed('plain');red=self.seed('red');blue=self.seed('blue');purple=self.seed('purple')
  marks=UserMarks(self.s)
  for aid,color in [('red','RED'),('blue','BLUE'),('purple','PURPLE')]:marks.observe({'id':aid,'color':color},self.now)
  ids=[r[1]['id'] for r in c._research_candidates()]
  self.assertNotIn(red,ids);self.assertEqual(ids[:2],[blue,purple])
 def test_blue_basic_repair_precedes_blue_preferred_optimization(self):
  from research_flow.user_marks import UserMarks
  c=self.coordinator();ordinary=self.seed('blue-improve');repair=self.seed('blue-basic',fails=['LOW_SUB_UNIVERSE_SHARPE'])
  marks=UserMarks(self.s)
  for aid in ('blue-improve','blue-basic'):marks.observe({'id':aid,'color':'BLUE'},self.now)
  self.assertEqual(c._research_candidates()[0][1]['id'],repair)
 def test_purple_annotation_reaches_research_goal_with_evidence(self):
  from research_flow.user_marks import UserMarks
  c=self.coordinator();tid=self.seed('purple')
  c.bridge.platform.detail=lambda aid:{'id':aid,'color':'PURPLE'}
  marks=UserMarks(self.s);marks.observe({'id':'purple','color':'PURPLE'},self.now)
  selected=c._select_research_task();payload=self.s.task(selected)['payload']
  self.assertIn('15%至30%',payload['goal']);self.assertEqual(payload['user_mark']['color'],'PURPLE')
  self.s.check_evidence([payload['user_mark']['source_evidence']])
 def test_latest_explicit_quality_failure_beats_pending_and_old_quality(self):
  c=self.coordinator();self.seed('pending',pending=['SELF_CORRELATION']);self.seed('old',fails=['LOW_FITNESS'],stamp='2026-11-20T12:00:00+08:00');new=self.seed('new',fails=['LOW_FITNESS'])
  selected=c._select_research_task();self.assertEqual(self.s.task(selected)['payload']['source_alpha'],'new')
 def test_unexecutable_baseline_skipped_without_rewriting_it(self):
  c=self.coordinator();bad=self.seed('cross','rank(f)+rank(cap)',fails=['LOW_FITNESS']);self.seed('good',fails=['LOW_FITNESS'])
  selected=c._select_research_task();self.assertEqual(self.s.task(selected)['payload']['source_alpha'],'good')
  self.assertEqual(self.s.task(bad)['state'],'QUEUED');self.assertNotIn('bridge_target_plan',self.s.task(bad)['payload'])
 def test_switch_hypothesis_requirement_survives_selection(self):
  c=self.coordinator();tid=self.seed('stagnant',fails=['LOW_FITNESS'])
  with self.s.con:
   p=dict(self.s.task(tid)['payload'],bridge_target_plan='opt',switch_hypothesis=True)
   self.s.con.execute('update tasks set payload=? where id=?',(encode(p),tid))
  selected=c._select_research_task();self.assertIn('同式单设置',self.s.task(selected)['payload']['goal']);self.assertIn('不重复已有窗口',self.s.task(selected)['payload']['goal'])
 def test_paid_head_does_not_starve_later_verified_free_seed(self):
  c=self.coordinator();self.seed('paid','rank(f)',fails=['LOW_FITNESS']);free=self.seed('free','rank(g)',fails=['LOW_FITNESS'])
  with self.s.con:
   p=self.s.task(free)['payload'];p['field']='g';self.s.con.execute('UPDATE tasks SET payload=? WHERE id=?',(encode(p),free))
  path=self.root/'30_runs/smart_opt/state.json';data=json.loads(path.read_text());data['counters']['paid'][c.bridge.quota_day()]=400;path.write_text(encode(data))
  (self.root/'foundation').mkdir(exist_ok=True);(self.root/'foundation/free_fields_usa_top3000_d1.json').write_text(encode({'zero_fields':['g'],'valid_through':'2099-01-01'}))
  calls=[]
  def field(name,settings):calls.append(name);return {'id':name,'alphaCount':0,'dataset':{'id':'ds'}}
  c.bridge.platform.field=field
  selected=c._select_research_task();self.assertEqual(self.s.task(selected)['payload']['field'],'g');self.assertEqual(calls,['g'])
 def test_failed_free_metadata_probes_rotate_with_bounded_requests(self):
  c=self.coordinator()
  for name in ['f','g','h']:
   tid=self.seed('free-'+name,'rank('+name+')',fails=['LOW_FITNESS']);payload=dict(self.s.task(tid)['payload'],field=name)
   with self.s.con:self.s.con.execute('UPDATE tasks SET payload=? WHERE id=?',(encode(payload),tid))
  path=self.root/'30_runs/smart_opt/state.json';data=json.loads(path.read_text());data['counters']['paid'][c.bridge.quota_day()]=400;path.write_text(encode(data))
  (self.root/'foundation').mkdir(exist_ok=True);(self.root/'foundation/free_fields_usa_top3000_d1.json').write_text(encode({'zero_fields':['f','g','h'],'valid_through':'2099-01-01'}))
  calls=[]
  def field(name,settings):calls.append(name);return {'id':name,'alphaCount':0 if name=='h' else 1}
  c.bridge.platform.field=field
  self.assertIsNone(c._select_research_task());self.assertEqual(calls,['f','g'])
  self.now+=61;selected=c._select_research_task();self.assertIsNotNone(selected);self.assertEqual(self.s.task(selected)['payload']['field'],'h');self.assertEqual(calls,['f','g','h'])
 def test_two_review_rejections_cool_lineage_without_economic_failure(self):
  c=self.coordinator();tid=self.seed('cool',fails=['LOW_FITNESS']);child=self.s.add_task('child','depth',self.s.task(tid)['direction'],dict(self.s.task(tid)['payload'],repair_of=tid,repair_attempt=1))
  waiting=self.s.add_task('waiting','depth',self.s.task(tid)['direction'],dict(self.s.task(tid)['payload'],repair_of=child,repair_attempt=1))
  for t in (tid,child):
   with self.s.con:self.s.con.execute("UPDATE tasks SET state='REJECTED' WHERE id=?",(t,))
  c._sync_source_reviews();self.assertIsNone(c._select_research_task())
  direction=self.s.con.execute('SELECT no_improvement,cool_until FROM directions WHERE key=?',(self.s.task(tid)['direction'],)).fetchone();self.assertEqual(tuple(direction),(0,0))
  self.assertGreater(c.s.con.execute('SELECT max(cool_until) FROM source_review_health').fetchone()[0],self.now)
  self.now+=21601;self.assertIsNotNone(c._select_research_task())
 def test_transport_failure_does_not_count_as_review_rejection(self):
  c=self.coordinator();tid=self.seed('transport',fails=['LOW_FITNESS'])
  with self.s.con:self.s.con.execute("UPDATE tasks SET state='BLOCKED' WHERE id=?",(tid,))
  child=self.s.add_task('retry','depth',self.s.task(tid)['direction'],dict(self.s.task(tid)['payload'],transport_retries=1))
  c._sync_source_reviews();selected=c._select_research_task();self.assertIsNotNone(selected)
  self.assertEqual(c.s.con.execute('SELECT count(*) FROM source_review_health WHERE rejections>0').fetchone()[0],0)
 def test_explicit_bridge_breadth_task_is_not_dropped(self):
  c=self.coordinator();tid=self.seed('breadth',fails=['LOW_FITNESS']);payload=dict(self.s.task(tid)['payload'],bridge_target_plan='opt')
  with self.s.con:self.s.con.execute("UPDATE tasks SET role='breadth',payload=? WHERE id=?",(encode(payload),tid))
  self.assertEqual(c._select_research_task(),tid)
 def test_strong_pending_signal_gets_reserved_exploration_opportunity(self):
  c=self.coordinator();self.seed('repair',fails=['LOW_FITNESS']);self.seed('pending',pending=['SELF_CORRELATION'])
  with self.s.con:
   for i in range(3):self.s.con.execute("INSERT INTO autonomous_research(task,day,started,state) VALUES(?,?,?,'REJECTED')",(self.tid,c.bridge.quota_day(),self.now))
  selected=c._select_research_task();self.assertEqual(self.s.task(selected)['payload']['source_class'],'CORRELATION_PENDING')
 def test_pending_seed_research_is_explicit_exploration(self):
  c=self.coordinator();self.seed('pending',pending=['PROD_CORRELATION','SELF_CORRELATION'])
  selected=c._select_research_task();p=self.s.task(selected)['payload'];self.assertEqual(p['source_class'],'CORRELATION_PENDING');self.assertEqual(p['research_kind'],'SIGNAL_AMPLIFICATION');self.assertEqual(p['confirmed_fails'],[])
 def test_health_report_separates_output_transport_and_unknown_legacy(self):
  c=self.coordinator()
  with self.s.con:
   for state in ['REJECTED','APPROVED','BLOCKED_MODEL_OUTPUT','MODEL_TRANSPORT_MODEL_NETWORK','BLOCKED_ModelError','RUNNING']:
    self.s.con.execute('INSERT INTO autonomous_research(task,day,started,state) VALUES(?,?,?,?)',(self.tid,c.bridge.quota_day(),self.now,state))
  counts=c._research_counts();self.assertEqual(counts['reviewed'],2);self.assertEqual(counts['format_failures'],1);self.assertEqual(counts['transport_failures'],1);self.assertEqual(counts['legacy_unknown'],1);self.assertEqual(counts['running'],1)

if __name__=='__main__':unittest.main()
