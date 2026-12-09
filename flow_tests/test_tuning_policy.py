import importlib.util,unittest
class TuningPolicyTests(unittest.TestCase):
 def policy(self):
  self.assertIsNotNone(importlib.util.find_spec('research_flow.tuning_policy'),'missing bottleneck decision policy')
  from research_flow import tuning_policy
  return tuning_policy
 def row(self,sh=2.2,fit=2.1,fail=None):
  checks=[dict(name=n,result='FAIL' if n==fail else 'PASS') for n in ('LOW_SHARPE','LOW_FITNESS','LOW_TURNOVER','HIGH_TURNOVER','CONCENTRATED_WEIGHT','LOW_SUB_UNIVERSE_SHARPE')]
  return dict(alpha='a',expr='rank(f)',mode='FULL',status='OK',sharpe=sh,fitness=fit,turnover=.2,checks=checks,fails=[fail] if fail else [],settings={'universe':'TOP3000'})
 def test_basic_fail_before_sc(self):
  self.assertEqual(self.policy().route(self.row(fail='LOW_SUB_UNIVERSE_SHARPE'),{'value':.8})['stage'],'REPAIR_BASIC')
 def test_all_basic_pass_requires_local_sc_before_more_metrics(self):
  p=self.policy().route(self.row(3.4,1.91));self.assertEqual(p['stage'],'WAIT_SC');self.assertFalse(p['research_allowed'])
 def test_double2_sc_failure_still_has_repair_path(self):
  p=self.policy().route(self.row(),{'value':.76});self.assertEqual(p['stage'],'REPAIR_SC');self.assertTrue(p['research_allowed'])
 def test_pc_confirmed_fail_retires_original_not_field(self):
  r=self.row();r['checks'].append(dict(name='PROD_CORRELATION',result='FAIL',value=.85,limit=.7))
  self.assertEqual(self.policy().route(r)['stage'],'RETIRE_ORIGINAL')
 def test_unknown_pc_is_pending_not_failure(self):
  p=self.policy().route(self.row(),{'value':.6});self.assertEqual(p['stage'],'WAIT_PC');self.assertFalse(p['research_allowed'])
 def test_missing_basic_checks_not_pass(self):
  r=self.row();r['checks']=None;p=self.policy().route(r);self.assertEqual(p['stage'],'WAIT_BASIC');self.assertFalse(p['basic_pass'])
 def test_sc_goal_cannot_be_won_by_fitness_without_sc_measurement(self):
  a=self.row();b=self.row(3,2.8);b['alpha']='b'
  p=self.policy().experiment(a,[b],{'a':{'value':.76}});self.assertEqual(p['incumbent']['alpha'],'a');self.assertFalse(p['progress']);self.assertEqual(p['next_stage'],'WAIT_VARIANT_SC')
 def test_sc_progress_preserves_ordinary_ra_floor(self):
  a=self.row();b=self.row(1.9,1.2);b['alpha']='b'
  p=self.policy().experiment(a,[b],{'a':{'value':.76},'b':{'value':.65}});self.assertEqual(p['incumbent']['alpha'],'b');self.assertTrue(p['progress'])
 def test_same_rounded_metrics_not_called_improvement(self):
  a=self.row(1.8,.91);b=dict(a,alpha='b',expr='ts_mean(f,1)')
  p=self.policy().experiment(a,[b]);self.assertEqual(p['observations'][0]['outcome'],'UNCHANGED_SUMMARY');self.assertFalse(p['progress'])
 def test_metric_gain_does_not_mask_new_basic_failure(self):
  a=self.row(1.8,.91);b=self.row(2.1,1.2,fail='LOW_SUB_UNIVERSE_SHARPE');b['alpha']='b'
  p=self.policy().experiment(a,[b]);self.assertEqual(p['incumbent']['alpha'],'a');self.assertFalse(p['progress'])

 def test_parameter_choice_must_match_real_variant(self):
  policy=self.policy();self.assertTrue(hasattr(policy,'validate_parameter_decision'))
  decision={'choice':'TRY_SINGLE_SETTING','reason':'历史基线提示股票池噪声','expected_effect':'减少噪声，可能减少覆盖','falsification':'Fit不改善即否定'}
  p={'parameter_decision':decision,'proposal':{'variants':[{'settings':{'universe':'TOP1000'}}]}}
  policy.validate_parameter_decision(p)
  p['proposal']['variants']=[{'expr':'rank(f)'}]
  with self.assertRaises(ValueError):policy.validate_parameter_decision(p)
 def test_parameter_deferral_requires_reason_and_no_setting_variant(self):
  policy=self.policy();self.assertTrue(hasattr(policy,'validate_parameter_decision'))
  with self.assertRaises(ValueError):policy.validate_parameter_decision({'proposal':{'variants':[]}})
  p={'parameter_decision':{'choice':'DEFER_WITH_EVIDENCE','reason':'同式参数历史已退化，改提取机制','expected_effect':'降低陈旧值噪声','falsification':'收益稳定性不改善'},'proposal':{'variants':[{'expr':'rank(f)'}]}}
  policy.validate_parameter_decision(p)
  p['proposal']['variants'][0]['settings']={'decay':4}
  with self.assertRaises(ValueError):policy.validate_parameter_decision(p)
 def test_sc_cache_must_be_fresh_complete_and_bound_to_current_pool(self):
  import json,tempfile
  from pathlib import Path
  from research_flow.tuning_context import verified_local_sc
  from tools.sc_refresh import pool_fingerprint
  root=Path(tempfile.mkdtemp(prefix='brain-tuning-proof-'));directory=root/'30_runs/delivery_watch/sc';directory.mkdir(parents=True)
  pool={'updated':'2026-12-06','alphas':{'submitted1':{'region':'USA'}}}
  (directory/'pool.json').write_text(json.dumps(pool))
  data=dict(alpha='a',region='USA',status='DONE',value=.6,expected=1,at=100,pool_fingerprint=pool_fingerprint(pool,'USA'),local=dict(compared=1,unfetched=0,uncomparable=0))
  path=directory/'a.json';path.write_text(json.dumps(data));self.assertIsNotNone(verified_local_sc(root,'a','USA',101))
  for change in [dict(at=-30000),dict(alpha='b'),dict(value=float('nan')),dict(expected=2,local=dict(compared=2,unfetched=0,uncomparable=0)),dict(pool_fingerprint='old')]:
   path.write_text(json.dumps(dict(data,**change)));self.assertIsNone(verified_local_sc(root,'a','USA',101))
 def test_verified_sc_goal_replaces_stale_exploration_goal_for_v2(self):
  p=self.policy();self.assertTrue(hasattr(p,'task_goal'))
  old='新机制探索，SC未知，不是已确认失败修复'
  goal=p.task_goal({'purposeful_tuning_v2':True,'user_mark':{'color':'BLUE'}},self.row(),{'value':.76},old)
  self.assertIn('REPAIR_SC',goal);self.assertNotIn('SC未知',goal)
  self.assertEqual(p.task_goal({},self.row(),{'value':.76},old),old)
 def test_standard_passing_candidate_with_sc_pc_continues_toward_double2(self):
  p=self.policy().route(self.row(1.64,1.59),{'value':.63},{'value':.67,'platform_result':'PASS'})
  self.assertEqual(p['stage'],'AMPLIFY_QUALITY');self.assertTrue(p['research_allowed']);self.assertFalse(p['can_submit'])
 def test_high_pc_proof_cannot_be_used_for_quality_amplification(self):
  p=self.policy().route(self.row(1.64,1.59),{'value':.63},{'value':.85,'platform_result':'FAIL'})
  self.assertEqual(p['stage'],'RETIRE_ORIGINAL');self.assertFalse(p['research_allowed'])
 def test_double2_after_correlation_stays_at_final_review(self):
  p=self.policy().route(self.row(),{'value':.63},{'value':.67,'platform_result':'PASS'})
  self.assertEqual(p['stage'],'FINAL_REVIEW');self.assertFalse(p['research_allowed'])
 def test_pc_proof_requires_fresh_identity_bound_check(self):
  import json,tempfile
  from pathlib import Path
  from research_flow.tuning_context import verified_platform_pc
  root=Path(tempfile.mkdtemp(prefix='brain-pc-proof-'));run=root/'30_runs/smart_hkg_d1_theme';run.mkdir(parents=True)
  settings={'region':'HKG','universe':'TOP800','delay':1,'simulationMode':'FULL'};row=dict(self.row(1.6,1.5),settings=settings,expr='rank(f)')
  detail={'code':'rank(f)','settings':settings,'mode':'FULL','color':None,'status':'UNSUBMITTED'}
  state={'checks':{'pc:a':{'alpha':'a','done':True,'value':.67,'finished':'1970-01-01T00:01:40+00:00'},'detail:a':{'done':True,'value':detail}}}
  path=run/'state.json';path.write_text(json.dumps(state));self.assertIsNotNone(verified_platform_pc(root,row,101))
  state['checks']['detail:a']['value']['code']='rank(other)';path.write_text(json.dumps(state));self.assertIsNone(verified_platform_pc(root,row,101))
  detail['code']='rank(f)';path.write_text(json.dumps(state));self.assertIsNone(verified_platform_pc(root,row,30000))
