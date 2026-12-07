import ast,re,unittest
from pathlib import Path
from types import SimpleNamespace
from tools.jobkey import tokenize,UnparseableExpression
R=Path(__file__).resolve().parents[1]
class WorkerBridgeTests(unittest.TestCase):
 def invoke(self,d):
  tree=ast.parse((R/'tools/smart_machine.py').read_text());cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='SmartMachine');method=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='_inject')
  ns={'wave':SimpleNamespace(load_blacklist=lambda:set()),'tokenize':tokenize,'UnparseableExpression':UnparseableExpression,'re':re};exec(compile(ast.Module(body=[method],type_ignores=[]),'worker-inject','exec'),ns)
  captured={};family={'id':'f','field':'f'}
  def opened(*args,**kwargs):captured.update(kwargs);return family
  m=SimpleNamespace(ai={'exclude_fields':{}},_dataset_fields=lambda _:[],_open_family=opened,_event=lambda *a,**kw:None)
  error=ns['_inject'](m,d);return error,family,captured
 def directive(self):return {'op':'inject','dataset':'ds','field':'f','type':'MATRIX','exprs':['ts_delta(f,5)'],'settings':{'simulationMode':'FULL'},'case_roles':['variant'],'baseline_expr':'rank(f)','research_control':{'expr':'rank(f)','jobkey':'baseline-key'}}
 def test_reused_control_not_relabelled_or_resimulated(self):
  error,family,captured=self.invoke(self.directive());self.assertIsNone(error);self.assertFalse(captured['cases'][0]['control']);self.assertEqual(family['seed_core'],'rank(f)');self.assertEqual(family['research_control']['jobkey'],'baseline-key')
 def test_invalid_roles_rejected_before_job_creation(self):
  d=self.directive();d['case_roles']=[];error,_,captured=self.invoke(d);self.assertIsInstance(error,str);self.assertFalse(captured)
 def test_old_inject_still_uses_first_control(self):
  d=self.directive();d.pop('case_roles');d.pop('baseline_expr');d.pop('research_control');error,family,captured=self.invoke(d);self.assertIsNone(error);self.assertTrue(captured['cases'][0]['control']);self.assertEqual(family['seed_core'],d['exprs'][0])
if __name__=='__main__':unittest.main()
