import unittest
from research_flow.diagnosis import facts,validate,validate_variants,bounded_input
class DiagnosisTests(unittest.TestCase):
 def record(self):return {'dataset':'ds','settings':{'region':'USA','universe':'TOP3000','delay':1,'simulationMode':'FULL'},'base':{'alpha':'a','expr':'rank(f)','mode':'FULL','status':'OK','sharpe':1.8,'fitness':.9},'final':{'a':{'fails':['LOW_FITNESS'],'pending':['PROD_CORRELATION']},'other':{'fails':['LOW_SHARPE']}}}
 def plan(self):return {'primary_issue':'LOW_FITNESS','axes':[{'axis':'TEMPORAL','reason':'检验有效窗口','falsification':'换窗后无改善'},{'axis':'MISSINGNESS','reason':'核对更新频率','falsification':'覆盖未改善'}],'known_limits':['尚未模拟']}
 def test_only_exact_baseline_failures_and_unknown_correlation(self):
  f=facts(self.record());self.assertEqual(f['confirmed_failures'],['LOW_FITNESS']);self.assertIn('PROD_CORRELATION',f['pending']);self.assertNotIn('LOW_SHARPE',f['allowed_issues'])
 def test_exact_failure_value_and_limit_reach_diagnosis(self):
  r=self.record();r['final']['a']['fails']=['LOW_SUB_UNIVERSE_SHARPE'];r['base']['checks']=[{'name':'LOW_SUB_UNIVERSE_SHARPE','result':'FAIL','value':1.46,'limit':1.47}]
  self.assertEqual(facts(r)['failure_details'],[{'name':'LOW_SUB_UNIVERSE_SHARPE','result':'FAIL','value':1.46,'limit':1.47}])
 def test_diagnoser_cannot_invent_failure(self):
  p=self.plan();p['primary_issue']='LOW_SHARPE'
  with self.assertRaises(ValueError):validate(p,facts(self.record()))
 def test_correlation_unknown_does_not_become_quality_repair(self):
  r=self.record();r['final']['a']['fails']=[];r['base'].update(sharpe=2.2,fitness=2.1);f=facts(r);self.assertEqual(f['allowed_issues'],['EXPLORATION','WAIT_CORRELATION'])
 def test_negative_signal_requires_reverse_without_declaring_dead(self):
  r=self.record();r['base']['sharpe']=-1.1;self.assertTrue(facts(r)['reverse_review_required'])
 def test_duplicate_axis_plan_rejected(self):
  p=self.plan();p['axes'][1]['axis']='TEMPORAL'
  with self.assertRaises(ValueError):validate(p,facts(self.record()))
 def test_variants_must_use_planned_distinct_axes(self):
  p=self.plan();v=[{'repair_axis':'TEMPORAL'},{'repair_axis':'MISSINGNESS'}];validate_variants(v,p)
  with self.assertRaises(ValueError):validate_variants([{'repair_axis':'TEMPORAL'}]*2,p)
  with self.assertRaises(ValueError):validate_variants([{'repair_axis':'GROUPING'}],p)
 def test_stagnation_requires_real_structure_change(self):
  plan={'axes':[{'axis':'MECHANISM'}]}
  with self.assertRaises(ValueError):validate_variants([{'repair_axis':'MECHANISM','expr':'ts_mean(f,60)'}],plan,require_switch=True,baseline='ts_mean(f,20)')
  validate_variants([{'repair_axis':'MECHANISM','expr':'ts_delta(f,5)'}],plan,require_switch=True,baseline='ts_mean(f,20)')
 def test_optional_memory_cannot_displace_complete_rules(self):
  import json
  data={'relevant_rule_clauses':['R'*28000],'experience_memory':['M'*5000],'learning_context':{'x':'L'*5000}}
  text=bounded_input(data);self.assertLessEqual(len(text.encode()),32000);self.assertEqual(json.loads(text)['relevant_rule_clauses'],data['relevant_rule_clauses']);self.assertTrue(data['experience_memory'])
  with self.assertRaises(ValueError):bounded_input({'relevant_rule_clauses':['R'*33000]})
if __name__=='__main__':unittest.main()

class StagnationContractTests(unittest.TestCase):
 def test_temporal_information_change_is_not_a_window_only_change(self):
  plan={'axes':[{'axis':'TEMPORAL'}]}
  validate_variants([{'repair_axis':'TEMPORAL','expr':'add(rank(f),rank(ts_delta(f,1)))'}],plan,require_switch=True,baseline='rank(f)')
  with self.assertRaises(ValueError):validate_variants([{'repair_axis':'TEMPORAL','expr':'ts_mean(f,60)'}],plan,require_switch=True,baseline='ts_mean(f,20)')

class TargetedSettingAfterStagnationTests(unittest.TestCase):
 def test_real_single_decay_probe_is_allowed_without_rewriting_baseline(self):
  plan={'axes':[{'axis':'DECAY'}]}
  validate_variants([{'expr':'rank(f)','repair_axis':'DECAY','settings':{'decay':4}}],plan,require_switch=True,baseline='rank(f)',baseline_settings={'decay':15})
  with self.assertRaises(ValueError):validate_variants([{'expr':'rank(f)','repair_axis':'DECAY','settings':{'decay':15}}],plan,require_switch=True,baseline='rank(f)',baseline_settings={'decay':15})
