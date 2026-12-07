import copy,json,unittest
from pathlib import Path
from flow_tests import test_bridge as fixture
from research_flow.bridge import Blocked
from research_flow.settings_catalog import SettingsCatalog
SCHEMA=json.loads((Path(__file__).resolve().parent/'fixtures/official_simulation_options.json').read_text())
class ParameterBridgeTests(unittest.TestCase):
 def test_hkg_case_settings_respect_parent_region(self):
  from tools.smart_policy import validate_case_settings
  d={'exprs':['rank(f)'],'settings':{'region':'HKG','instrumentType':'EQUITY','delay':1},'case_settings':[{'region':'HKG','delay':1,'decay':15}]}
  self.assertIsNone(validate_case_settings(d));self.assertIsNone(validate_case_settings(d,{'region':'HKG','delay':1,'instrumentType':'EQUITY'}))
  self.assertIsNotNone(validate_case_settings(d,{'region':'USA','delay':1,'instrumentType':'EQUITY'}))
 proposal=fixture.BridgeTests.proposal
 def setUp(self):
  fixture.BridgeTests.setUp(self)
  self.bridge.platform.settings_options=lambda:copy.deepcopy(SCHEMA)
  self.calls=[]
  original=self.bridge.platform.field
  self.bridge.platform.field=lambda name,settings:(self.calls.append(dict(settings)) or original(name,settings))
 def prepare(self,override,expr='rank(f)'):
  task=self.s.task(self.tid);task['result']['proposal']['variants']=[{'expr':expr,'fields':['f'],'mechanism':'observed failure hypothesis','changed_axis':'single setting','falsification':'FULL no improvement','settings':override}]
  self.bridge._authorize=lambda tid:(task,{'ai':{}})
  return self.bridge.prepare(self.tid)
 def test_top1000_keeps_control_and_per_case_jobkey(self):
  m=self.prepare({'universe':'TOP1000'});self.assertEqual(len(m['new']),2)
  control,variant=m['new'];self.assertEqual(control['settings']['universe'],'TOP3000');self.assertEqual(variant['settings']['universe'],'TOP1000')
  self.assertNotEqual(control['jobkey'],variant['jobkey']);self.assertIn('TOP1000',[c['universe'] for c in self.calls])
 def test_official_rejects_unknown_type_range_and_mixed_change(self):
  for override,expr in [({'universe':'UNKNOWN'},'rank(f)'),({'decay':True},'rank(f)'),({'decay':513},'rank(f)'),({'truncation':float('nan')},'rank(f)'),({'decay':8,'neutralization':'INDUSTRY'},'rank(f)'),({'decay':8},'ts_delta(f,5)'),({'simulationMode':'QUICK'},'rank(f)')]:
   with self.subTest(override=override):
    with self.assertRaises(Blocked):self.prepare(override,expr)
 def test_allowed_neutralization_and_numeric_parameters(self):
  for key,value in [('neutralization','INDUSTRY'),('decay',8),('truncation',.05),('nanHandling','OFF'),('pasteurization','OFF'),('maxTrade','OFF'),('maxPosition','ON')]:
   with self.subTest(key=key):self.assertEqual(self.prepare({key:value})['new'][1]['settings'][key],value)
