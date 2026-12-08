import unittest,json
from flow_tests import test_bridge as fixture
from research_flow.store import encode
class TuningFollowupTests(unittest.TestCase):
 proposal=fixture.BridgeTests.proposal
 write_results=fixture.BridgeTests.write_results
 def setUp(self):fixture.BridgeTests.setUp(self)
 def finish(self):
  h=self.bridge.publish(self.tid);self.write_results(h['manifest']);self.bridge.reconcile();return h
 def test_refresh_enriches_queued_child_without_duplication(self):
  self.finish();before=self.s.con.execute('select task from bridge_feedback').fetchone()[0]
  self.bridge.refresh_tuning_routes();self.bridge.refresh_tuning_routes()
  after=self.s.con.execute('select task from bridge_feedback').fetchone()[0];self.assertEqual(before,after)
  p=self.s.task(after)['payload'];self.assertTrue(p['purposeful_tuning_v2']);self.assertIn('股票池',p['goal'])
 def test_double2_sc_failed_gets_followup_after_delayed_sc(self):
  h=self.bridge.publish(self.tid);self.write_results(h['manifest'])
  path=self.root/'30_runs/wave_sm_opt/results.jsonl';rows=[json.loads(x) for x in path.read_text().splitlines()]
  names=('LOW_SHARPE','LOW_FITNESS','LOW_TURNOVER','HIGH_TURNOVER','CONCENTRATED_WEIGHT','LOW_SUB_UNIVERSE_SHARPE')
  for r in rows:r.update(sharpe=2.2,fitness=2.1,checks=[dict(name=n,result='PASS') for n in names],fails=[])
  path.write_text('\n'.join(encode(x) for x in rows)+'\n');self.bridge.reconcile()
  self.assertIsNone(self.s.con.execute('select task from bridge_feedback').fetchone()[0])
  self.bridge._tuning_sc=lambda row:{'value':.76}
  self.bridge.refresh_tuning_routes()
  child=self.s.con.execute('select task from bridge_feedback').fetchone()[0]
  self.assertIsNotNone(child);self.assertEqual(self.s.task(child)['payload']['tuning_stage'],'REPAIR_SC')
 def test_delayed_variant_sc_keeps_followup_pending(self):
  h=self.bridge.publish(self.tid);self.write_results(h['manifest'])
  path=self.root/'30_runs/wave_sm_opt/results.jsonl';rows=[json.loads(x) for x in path.read_text().splitlines()]
  names=('LOW_SHARPE','LOW_FITNESS','LOW_TURNOVER','HIGH_TURNOVER','CONCENTRATED_WEIGHT','LOW_SUB_UNIVERSE_SHARPE')
  for r in rows:r.update(sharpe=2.2,fitness=2.1,checks=[dict(name=n,result='PASS') for n in names],fails=[])
  path.write_text('\n'.join(encode(x) for x in rows)+'\n')
  control=next(x['jobkey'] for x in h['manifest']['new']+h['manifest']['reused'] if x['role']=='control')
  self.bridge._tuning_sc=lambda row:{'value':.76} if row['jobkey']==control else None
  self.bridge.reconcile();self.bridge.refresh_tuning_routes()
  self.assertIsNone(self.s.con.execute('select task from bridge_feedback').fetchone()[0])

 def test_excluded_variant_does_not_block_sc_followup(self):
  from research_flow.tuning_policy import BASIC
  a=dict(alpha='a',role='control',expr='rank(f)',mode='FULL',status='OK',sharpe=2.2,fitness=2.1,turnover=.2,settings=self.settings,checks=[dict(name=n,result='PASS') for n in BASIC],fails=[])
  b=dict(a,alpha='b',role='variant')
  directory=self.root/'30_runs/user_marks';directory.mkdir(parents=True)
  (directory/'rejections.json').write_text(encode({'items':{'b':{'reason':'PC高，原候选退出'}}}))
  self.bridge._tuning_sc=lambda row:{'value':.76} if row['alpha']=='a' else None
  d=self.bridge._tuning_decision([a,b]);self.assertEqual(d['next_stage'],'REPAIR_SC');self.assertTrue(d['research_allowed'])
 def test_same_incumbent_generation_deduplicates_across_handoffs(self):
  h=self.finish();row=self.s.con.execute('select evidence from bridge_feedback').fetchone();path=self.s.con.execute('select path from evidence where id=?',(row[0],)).fetchone()[0]
  from pathlib import Path
  body=json.loads(Path(path).read_text());decision=self.bridge._tuning_decision(body['results'])
  first=self.bridge._make_tuning_followup(h,body,decision)
  second=self.bridge._make_tuning_followup(dict(h,id=h['id']+'-other'),body,decision)
  self.assertEqual(first,second)
 def test_refresh_moves_only_unstarted_stagnant_followup_to_required_new_hypothesis(self):
  h=self.bridge.publish(self.tid);self.write_results(h['manifest'])
  path=self.root/'30_runs/wave_sm_opt/results.jsonl';rows=[json.loads(l) for l in path.read_text().splitlines()]
  control=next(c['jobkey'] for c in h['manifest']['new']+h['manifest']['reused'] if c['role']=='control')
  for r in rows:r.update(sharpe=1.9 if r['jobkey']==control else 1.3,fitness=1.8 if r['jobkey']==control else .9)
  path.write_text('\n'.join(encode(r) for r in rows)+'\n');self.bridge.reconcile()
  row=self.s.con.execute('select task from bridge_feedback').fetchone();child=row[0];parent=self.s.task(self.tid)
  self.s.con.execute('UPDATE directions SET no_improvement=2,cool_until=? WHERE key=?',(self.now+86400,parent['direction']));self.s.con.commit()
  self.bridge.refresh_tuning_routes();current=self.s.task(child)
  self.assertNotEqual(current['direction'],parent['direction'])
  self.assertTrue(current['payload']['switch_hypothesis'])
  self.assertEqual(self.s.con.execute('SELECT cool_until FROM directions WHERE key=?',(parent['direction'],)).fetchone()[0],self.now+86400)
