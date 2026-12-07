import unittest,copy
from research_flow import diagnosis
class DiagnosisBindingTests(unittest.TestCase):
 def bind(self,variants,axes):
  self.assertTrue(hasattr(diagnosis,'bind_axes'))
  return diagnosis.bind_axes(variants,{'axes':[{'axis':a} for a in axes]})
 def test_single_diagnosed_axis_binds_missing_metadata_without_changing_expression(self):
  original=[dict(expr='ts_delta(f,5)',fields=['f'],mechanism='change',changed_axis='new mechanism')];before=copy.deepcopy(original)
  compiled,proof=self.bind(original,['MECHANISM'])
  self.assertEqual(compiled[0]['repair_axis'],'MECHANISM');self.assertEqual(compiled[0]['expr'],original[0]['expr']);self.assertEqual(original,before)
  self.assertEqual(proof[0]['basis'],'ONLY_DIAGNOSED_AXIS');self.assertFalse(proof[0]['semantic_change_verified'])
 def test_ambiguous_or_wrong_axis_not_guessed(self):
  for variants,axes in [([{'expr':'rank(f)'}],['MECHANISM','TEMPORAL']),([{'expr':'rank(f)','repair_axis':'GROUPING'}],['MECHANISM'])]:
   with self.assertRaises(ValueError):self.bind(variants,axes)
 def test_actual_setting_mismatch_still_rejected_after_binding(self):
  compiled,_=self.bind([{'expr':'rank(f)','settings':{'decay':8}}],['UNIVERSE'])
  with self.assertRaises(ValueError):diagnosis.validate_variants(compiled,{'axes':[{'axis':'UNIVERSE'}]},baseline_settings={'decay':4})
