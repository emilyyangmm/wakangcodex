import json,sys,tempfile,time,unittest,math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from sc_refresh import LocalSCRefresh,pool_fingerprint
class SCRefreshTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp(prefix='brain-sc-refresh-'));self.now=time.time();self.meta={'updated':self.now,'alphas':{'submitted':{'region':'USA','submitted':'2026-01-01'}}};self.calls=[]
  self.series={f'2023-{i//28+1:02d}-{i%28+1:02d}':math.sin(i/3)+i*.1 for i in range(100)}
 def service(self,missing=None):
  def fetch(client,aid):
   self.calls.append(aid)
   return ('wait',30) if aid==missing else ('ok',self.series)
  return LocalSCRefresh(self.root,lambda:object(),clock=lambda:self.now,fetch_pool=lambda:self.meta,fetch_pnl=fetch)
 def test_real_local_tool_recalculates_and_binds_pool(self):
  out=self.service().calculate('candidate','USA');self.assertEqual(out['status'],'DONE');self.assertAlmostEqual(out['value'],1);self.assertEqual(out['local']['unfetched'],0);self.assertEqual(out['local']['compared'],1)
 def test_pool_change_invalidates_cached_value(self):
  service=self.service();old=service.calculate('candidate','USA');self.meta['alphas']['new']={'region':'USA','submitted':'2026-02-01'}
  new=service.calculate('candidate','USA');self.assertNotEqual(old['pool_fingerprint'],new['pool_fingerprint']);self.assertEqual(new['local']['compared'],2)
 def test_missing_member_never_becomes_pass(self):
  out=self.service('submitted').calculate('candidate','USA');self.assertNotEqual(out['status'],'DONE');self.assertIsNone(out.get('value'));self.assertGreater(out.get('missing',0),0)
 def test_same_pool_uses_cached_result_without_network_repeat(self):
  service=self.service();service.calculate('candidate','USA');n=len(self.calls);service.calculate('candidate','USA');self.assertEqual(len(self.calls),n)
 def test_uncomparable_member_is_incomplete(self):
  service=self.service();service.fetch_pnl=lambda c,a:('ok',{'2023-01-01':1} if a=='submitted' else self.series)
  out=service.calculate('candidate','USA');self.assertNotEqual(out['status'],'DONE');self.assertIsNone(out.get('value'))
 def test_request_budget_bounds_missing_series_downloads(self):
  for i in range(20):self.meta['alphas']['x'+str(i)]={'region':'USA'}
  out=self.service().calculate('candidate','USA');self.assertLessEqual(len(self.calls),4);self.assertNotEqual(out['status'],'DONE')
if __name__=='__main__':unittest.main()
