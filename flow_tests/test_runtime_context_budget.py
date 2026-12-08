import copy,json,unittest
from pathlib import Path
from research_flow.live import compact_research_packet
class RuntimeContextBudgetTests(unittest.TestCase):
 def test_real_insiders_audit_omits_only_unreferenced_optional_examples(self):
  from research_flow.live import build_audit_input
  x=json.loads((Path(__file__).parent/'fixtures/insiders_audit_oversize.json').read_text())
  for index,variant in enumerate(x['proposal']['proposal']['variants'],1):
   part=copy.deepcopy(x['proposal']);part['proposal']['variants']=[variant]
   part['forum_comparisons']=[m for m in part['forum_comparisons'] if m.get('role')=='control' or m.get('variant_index')==index]
   for m in part['forum_comparisons']:
    if m.get('role')!='control':m['variant_index']=1
   text=build_audit_input(x['context'],part,max_bytes=36000);v=json.loads(text)
   self.assertLessEqual(len(text.encode()),36000)
   self.assertEqual(v['research']['proposal'],part['proposal'])
   self.assertEqual(v['original_input']['relevant_rule_clauses'],x['context']['relevant_rule_clauses'])
   self.assertEqual(v['original_input']['repair_context']['review_feedback'],x['context']['repair_context']['review_feedback'])
 def test_real_sc_research_packet_fits_without_losing_rules_or_raw_facts(self):
  context=json.loads((Path(__file__).parent/'fixtures/tuning_context_oversize.json').read_text());original=copy.deepcopy(context)
  prompt=compact_research_packet(context)
  self.assertLessEqual(len(prompt.encode()),36000)
  value=json.loads(prompt)
  for key in ('relevant_rule_clauses','historical_source_excerpt','tuning_context','tuning_policy'):
   self.assertEqual(value[key],original[key])
  self.assertEqual(value['task_packet']['rule_sources'],original['task_packet']['rule_sources'])
  self.assertEqual(value['diagnosis']['plan'],original['diagnosis']['plan'])

 def test_only_codex_can_use_bounded_essential_context_fallback(self):
  import tempfile
  from research_flow import live
  from research_flow.model import CodexClient,ModelError
  self.assertTrue(hasattr(live,'research_context_client'))
  context={'relevant_rule_clauses':[{'text':'R'*33000}]}
  client=CodexClient(Path(tempfile.mkdtemp(prefix='brain-context-client-')))
  selected,prompt,limit=live.research_context_client(client,context)
  self.assertEqual(limit,36000);self.assertEqual(selected.max_prompt_bytes,36000)
  self.assertEqual(json.loads(prompt)['relevant_rule_clauses'],context['relevant_rule_clauses'])
  with self.assertRaises(ModelError):live.research_context_client(object(),context)
  with self.assertRaises(ModelError):live.research_context_client(client,{'relevant_rule_clauses':[{'text':'R'*37000}]})

 def test_repeated_compaction_preserves_required_variant_fields(self):
  context={'relevant_rule_clauses':[{'text':'R'*31000}],'forum_references':['F'*2000],'contract':{'variant_schema':{'expr':'full expression','fields':'exact fields','mechanism':'reason','changed_axis':'single axis','falsification':'counterevidence','settings':'optional single setting'}}}
  first=json.loads(compact_research_packet(context));second=json.loads(compact_research_packet(context))
  expected={'expr','fields','mechanism','changed_axis','falsification','settings'}
  self.assertEqual(set(first['contract']['variant_schema']['required']),expected)
  self.assertEqual(set(second['contract']['variant_schema']['required']),expected)

 def test_output_object_shape_survives_compaction(self):
  shape={'proposal':{'baseline_expr':'measured expression','variants':[{'expr':'expanded expression','repair_axis':'exact axis'}]}}
  context={'relevant_rule_clauses':[{'text':'R'*31000}],'forum_references':['F'*2000],'contract':{'output_shape':shape,'settings_output_rule':'only one changed setting; otherwise omit'}}
  compact=json.loads(compact_research_packet(context))
  self.assertEqual(compact['contract']['output_shape'],shape)
  self.assertIn('otherwise omit',compact['contract']['settings_output_rule'])

 def test_single_variant_audit_keeps_full_proposal_and_rules_within_bound(self):
  from research_flow.live import build_audit_input
  raw=json.loads((Path(__file__).parent/'fixtures/single_variant_audit_oversize.json').read_text())
  prompt=build_audit_input(raw['context'],raw['proposal'],max_bytes=36000)
  self.assertLessEqual(len(prompt.encode()),36000);v=json.loads(prompt)
  self.assertEqual(v['original_input']['relevant_rule_clauses'],raw['context']['relevant_rule_clauses'])
  self.assertEqual(v['research']['proposal'],raw['proposal']['proposal'])
  self.assertEqual(v['research']['parameter_decision'],raw['proposal']['parameter_decision'])

 def test_repair_audit_keeps_previous_rejection_and_every_user_clause(self):
  from research_flow.live import build_audit_input
  x=json.loads((Path(__file__).parent/'fixtures/repaired_single_axis_audit.json').read_text())
  text=build_audit_input(x['context'],x['proposal'],max_bytes=36000);v=json.loads(text)
  self.assertLessEqual(len(text.encode()),36000)
  self.assertEqual(v['original_input']['relevant_rule_clauses'],x['context']['relevant_rule_clauses'])
  self.assertEqual(v['original_input']['repair_context']['review_feedback'],x['context']['repair_context']['review_feedback'])
  self.assertEqual(v['research']['proposal'],x['proposal']['proposal'])

 def test_theme_audit_keeps_rules_proposal_and_same_field_history(self):
  from research_flow.live import build_audit_input
  x=json.loads((Path(__file__).parent/'fixtures/theme_audit_optional_oversize.json').read_text())
  text=build_audit_input(x['context'],x['proposal'],max_bytes=36000);v=json.loads(text)
  self.assertLessEqual(len(text.encode()),36000)
  self.assertEqual(v['original_input']['relevant_rule_clauses'],x['context']['relevant_rule_clauses'])
  self.assertEqual(v['research']['proposal'],x['proposal']['proposal'])
  self.assertEqual(v['original_input']['tuning_context']['regional_experience']['examples'],x['context']['tuning_context']['regional_experience']['examples'])

 def test_longer_live_proposals_keep_actionable_evidence_in_audit(self):
  from research_flow.live import build_audit_input
  for tid in (1281,1282):
   x=json.loads((Path(__file__).parent/f'fixtures/audit_overflow_{tid}.json').read_text())
   text=build_audit_input(x['context'],x['proposal'],max_bytes=36000);v=json.loads(text)
   self.assertLessEqual(len(text.encode()),36000)
   for k in ('proposal','known_limits','parameter_decision','hypothesis'):
    self.assertEqual(v['research'][k],x['proposal'][k])
   self.assertEqual(v['original_input']['relevant_rule_clauses'],x['context']['relevant_rule_clauses'])

 def test_execution_repair_research_keeps_feedback_and_prior_formulas(self):
  x=json.loads((Path(__file__).parent/'fixtures/execution_repair_research_context.json').read_text())
  text=compact_research_packet(x);v=json.loads(text)
  self.assertLessEqual(len(text.encode()),36000)
  self.assertEqual(v['relevant_rule_clauses'],x['relevant_rule_clauses'])
  self.assertEqual(v['repair_context']['review_feedback'],x['repair_context']['review_feedback'])
  old=x['repair_context']['prior_proposal']['proposal'];new=v['repair_context']['prior_proposal']['proposal']
  self.assertEqual(new['baseline_expr'],old['baseline_expr'])
  self.assertEqual([a['expr'] for a in new['variants']],[a['expr'] for a in old['variants']])

 def test_repair_target_deduplicates_only_matching_quality_contract(self):
  x=json.loads((Path(__file__).parent/'fixtures/execution_repair_research_context_v2.json').read_text())
  v=json.loads(compact_research_packet(x))
  self.assertLessEqual(len(json.dumps(v,ensure_ascii=False,separators=(',',':')).encode()),36000)
  self.assertEqual(v['relevant_rule_clauses'],x['relevant_rule_clauses'])
  self.assertEqual(v['repair_context']['review_feedback'],x['repair_context']['review_feedback'])
  self.assertEqual(v['contract']['user_quality_target'],x['contract']['user_quality_target'])

 def test_audit_never_drops_the_actual_previous_experiment(self):
  from research_flow.live import build_audit_input
  x=json.loads((Path(__file__).parent/'fixtures/previous_experiment_audit.json').read_text())
  v=json.loads(build_audit_input(x['context'],x['proposal'],max_bytes=36000))
  self.assertEqual(v['original_input']['tuning_policy']['previous_experiment'],x['context']['tuning_policy']['previous_experiment'])
  self.assertEqual(v['research']['proposal'],x['proposal']['proposal'])
