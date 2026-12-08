import json,shutil,unittest
from pathlib import Path
from flow_tests.test_memory import MemoryTests
from research_flow.diagnosis import validate_variants
from research_flow.tuning_context import build

class TargetedParameterTests(MemoryTests):
 def test_single_universe_change_is_recorded_with_actual_settings(self):
  a=self.job('rank(foo)',2.1,1.5);b=self.job('rank(foo)',2.2,1.9,universe='TOP1000')
  self.feedback('universe',a,b);self.m.refresh()
  rows=[r for r in self.m.retrieve('dsA',self.settings,100) if r['kind']=='COMPARISON']
  self.assertEqual(len(rows),1)
  self.assertEqual(rows[0]['comparison_type'],'SETTINGS_ONE_FACTOR')
  self.assertEqual(rows[0]['settings_change'],{'universe':{'before':'TOP3000','after':'TOP1000'}})
  self.assertEqual(rows[0]['variant_settings']['universe'],'TOP1000')
 def test_multiple_changes_or_expression_change_are_not_parameter_experience(self):
  a=self.job('rank(foo)',2.1,1.5)
  for n,b in enumerate([self.job('rank(foo)',2.2,1.9,universe='TOP1000',decay=8),self.job('ts_mean(foo,5)',2.2,1.9,universe='TOP1000')]):self.feedback('invalid'+str(n),a,b)
  self.m.refresh();self.assertEqual(self.m.report()['comparisons'],0)
 def test_missing_scope_does_not_crash_context(self):
  directory=self.root/'tracking/official_simulation_options';directory.mkdir(parents=True)
  schema=Path(__file__).resolve().parent/'fixtures/official_simulation_options.json'
  (directory/'options.json').write_text(schema.read_text())
  self.assertEqual(build(self.s,{}, {})['status'],'WAIT_SCOPE_OPTIONS')
 def test_parameter_axis_must_match_actual_changed_setting(self):
  p={'axes':[{'axis':'UNIVERSE'},{'axis':'DECAY'}]}
  validate_variants([{'repair_axis':'UNIVERSE','settings':{'universe':'TOP1000'}}],p,baseline_settings=self.settings)
  with self.assertRaises(ValueError):validate_variants([{'repair_axis':'UNIVERSE','settings':{'decay':8}}],p,baseline_settings=self.settings)

class ActualExperimentViewTests(unittest.TestCase):
 def test_previous_observation_contains_matched_actual_expression(self):
  from research_flow.tuning_context import attach_actual_experiments
  previous={'observations':[{'alpha':'trial','delta':{'sharpe':-.02},'settings_change':{}}]}
  record={'previous_experiment':{'base':{'expr':'rank(f)'},'results':[{'alpha':'trial','expr':'rank(ts_mean(f,63))','sharpe':1.21,'fitness':.83,'turnover':.0252}]}}
  view=attach_actual_experiments(record,previous)
  self.assertEqual(view['observations'][0]['tested_expr'],'rank(ts_mean(f,63))')
  self.assertEqual(view['observations'][0]['metrics']['sharpe'],1.21)
  self.assertEqual(view['control_expr'],'rank(f)')
