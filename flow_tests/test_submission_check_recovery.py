import unittest,tempfile
from pathlib import Path
from types import SimpleNamespace
from tools.check_recovery import CheckRecovery
class SubmissionCheckRecoveryTests(unittest.TestCase):
 def test_pc_uses_real_check_and_parses_completed_check(self):
  calls=[];payload={'is':{'checks':[{'name':'PROD_CORRELATION','result':'PASS','value':.61,'limit':.7}]}}
  def get(url):calls.append(url);return SimpleNamespace(status_code=200,headers={},text='{}',json=lambda:payload)
  r=CheckRecovery(Path(tempfile.mkdtemp(prefix='brain-realpc-')),get,lambda:1000000);r.begin();v=r.check('pc','a')
  self.assertTrue(calls[0].endswith('/alphas/a/check'));self.assertTrue(v['done']);self.assertEqual(v['value'],.61);self.assertEqual(v['platform_result'],'PASS')
 def test_pending_check_and_429_do_not_become_pass(self):
  for status,headers,text in [(200,{'Retry-After':'20'},''),(429,{},'')]:
   r=CheckRecovery(Path(tempfile.mkdtemp(prefix='brain-realpc-')),lambda u:SimpleNamespace(status_code=status,headers=headers,text=text),lambda:1000000)
   r.begin();v=r.check('pc','a');self.assertFalse(v['done']);self.assertIsNone(v['value']);self.assertGreaterEqual(v['next_at'],1000020)
 def test_explicit_failed_pc_is_recorded_without_becoming_unknown(self):
  payload={'is':{'checks':[{'name':'PROD_CORRELATION','result':'FAIL','value':.85,'limit':.7}]}}
  r=CheckRecovery(Path(tempfile.mkdtemp(prefix='brain-realpc-')),lambda u:SimpleNamespace(status_code=200,headers={},text='{}',json=lambda:payload),lambda:1000000)
  r.begin();v=r.check('pc','a');self.assertTrue(v['done']);self.assertEqual(v['value'],.85);self.assertEqual(v['platform_result'],'FAIL')
 def test_running_pc_checks_are_polled_before_starting_more(self):
  calls=[]
  def get(url):calls.append(url);return SimpleNamespace(status_code=200,headers={'Retry-After':'1'},text='')
  r=CheckRecovery(Path(tempfile.mkdtemp(prefix='brain-realpc-')),get,lambda:1000000);r.begin(4)
  r.check('pc','a');r.check('pc','b');third=r.check('pc','c')
  self.assertEqual(len(calls),2);self.assertEqual(third['status'],'WAIT_PC_CAPACITY')
 def test_native_worker_reads_real_pc_check_response(self):
  import sys
  sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
  from smart_machine import SmartMachine
  data={'is':{'checks':[{'name':'PROD_CORRELATION','result':'PASS','value':.61,'limit':.7}]}}
  self.assertEqual(SmartMachine._parse_check('pc',data),.61)
  data['is']['checks'][0]['result']='PENDING'
  self.assertIsNone(SmartMachine._parse_check('pc',data))
 def test_platform_pc_error_is_visible_and_evidence_is_kept(self):
  payload={'is':{'checks':[{'name':'PROD_CORRELATION','result':'ERROR','limit':.7}]}}
  r=CheckRecovery(Path(tempfile.mkdtemp(prefix='brain-realpc-')),lambda u:SimpleNamespace(status_code=200,headers={},text='{}',json=lambda:payload),lambda:1000000)
  r.begin();v=r.check('pc','a');self.assertFalse(v['done']);self.assertIsNone(v['value']);self.assertEqual(v['status'],'PLATFORM_ERROR');self.assertEqual(v['platform_result'],'ERROR');self.assertTrue(Path(v['evidence']).exists())
