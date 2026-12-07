import json,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from check_recovery import CheckRecovery
import delivery_watch as D
import smart_machine as M
import test_delivery as fixtures

class RecoveryTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp(prefix='brain-recovery-'));self.now=1000000;self.calls=[]
 def service(self,payload=None,text='{}',code=200):
  def get(url):
   self.calls.append(url)
   body={'is':{'checks':[{'name':'PROD_CORRELATION','result':'PASS','value':payload.get('max'),'limit':.7}]}} if isinstance(payload,dict) and 'max' in payload else payload
   return SimpleNamespace(status_code=code,headers={},text=text,json=lambda:body)
  return CheckRecovery(self.root,get,lambda:self.now)
 def test_blank_is_unknown_and_bounded_then_restarts_after_cooling(self):
  r=self.service(text='')
  for _ in range(40):
   r.begin();c=r.check('pc','a');self.now+=60
  self.assertLessEqual(len(self.calls),12);self.assertFalse(c['done']);self.assertIsNone(c['value'])
  self.now=c['next_at'];r.begin();r.check('pc','a');self.assertEqual(r.data['pc:a']['attempts'],1)
 def test_cache_survives_restart_and_budget_bounds_requests(self):
  r=self.service({'max':.4});r.begin(1);self.assertTrue(r.check('pc','a')['done']);r.check('pc','b');self.assertEqual(len(self.calls),1)
  r=self.service({'max':.5});r.begin();self.assertEqual(r.check('pc','a')['value'],.4);self.assertEqual(len(self.calls),1)
 def test_bad_and_nonfinite_results_never_pass(self):
  for payload in ({'max':float('nan')},{'max':None},{}):
   r=self.service(payload);r.begin();self.assertFalse(r.check('pc',str(len(self.calls)))['done'])
 def test_old_closed_candidate_recovers_pc_and_yearly_without_worker_write(self):
  fixture=fixtures.DeliveryTests();fixture.setUp();live=fixture.prepare_run();root=fixture.root;now=fixture.now
  statepath=root/'30_runs/smart_x/state.json';state=json.loads(statepath.read_text())
  state['checks']['pc:a'].update(value=None,done=True)
  state['checks']['yearly:a'].update(value=None,done=True)
  statepath.write_text(json.dumps(state));before=statepath.read_bytes()
  calls=[]
  def get(url):
   calls.append(url);payload={'is':{'checks':[{'name':'PROD_CORRELATION','result':'PASS','value':.4,'limit':.7}]}} if url.endswith('/check') else {'schema':{'properties':[{'name':'year'},{'name':'sharpe'}]},'records':[[2022,2],[2023,2]]}
   return SimpleNamespace(status_code=200,headers={},text='{}',json=lambda:payload)
  recovery=CheckRecovery(root,get,lambda:now)
  pool={'alphas':{'new':{'region':'USA'}}}
  from sc_refresh import pool_fingerprint
  cached={'status':'DONE','value':.3,'at':now,'finished':D.stamp(now),'pool_fingerprint':pool_fingerprint(pool,'USA'),'expected':1,'local':{'compared':1,'unfetched':0,'uncomparable':0}}
  report=D.tick(root,['x'],lambda _:live,lambda *a:True,now,sc_refresh=lambda *a:cached,sc_pool=lambda:pool,sc_cached=lambda *a:cached,recovery=recovery)
  self.assertEqual(len(calls),2);self.assertEqual(len(report['ready']),1);self.assertEqual(len(report['candidates']),1);self.assertEqual(before,statepath.read_bytes())
  live['color']='RED';calls.clear()
  report=D.tick(root,['x'],lambda _:live,lambda *a:True,now+400,sc_refresh=lambda *a:cached,sc_pool=lambda:pool,sc_cached=lambda *a:cached,recovery=recovery)
  self.assertFalse(report['ready']);self.assertFalse(calls)
 def test_missing_basic_sc_expires_without_platform_fallback(self):
  m=object.__new__(M.SmartMachine);m.clock=lambda:100000;m.state={'checks':{}};m._finish_check=lambda c,v:c.update(done=True,value=v)
  c={'created':0,'alpha':'a','family':None};m._do_local_sc(c)
  self.assertTrue(c['done']);self.assertTrue(c['blocked_basic'])
 def test_required_warning_never_ready(self):
  fixture=fixtures.DeliveryTests();fixture.setUp();row,state,live=fixture.sample();d=state['checks']['detail:a']['value'];d['checks'][D.P.REQUIRED_CHECKS[0]][0]='WARNING'
  self.assertNotEqual(D.P.final_verdict(d,.3,.3,[[2022,1],[2023,1]])['status'],'READY')
 def test_pp_cannot_bypass_unknown_pc_or_ppc(self):
  fixture=fixtures.DeliveryTests();fixture.setUp();row,state,live=fixture.sample();d=state['checks']['detail:a']['value']
  d['checks'].update(LOW_ROBUST_UNIVERSE_SHARPE=['PASS',2,1],LOW_ASI_JPN_SHARPE=['PASS',2,1])
  old=dict(D.P.PROFILE)
  try:
   D.P.set_profile('power_pool')
   verdict=D.P.final_verdict(d,None,.3,[[2022,1],[2023,1]])
   self.assertIn('PROD_CORRELATION',verdict['pending']);self.assertIn('POWER_POOL_CORRELATION',verdict['pending'])
   d['checks']['POWER_POOL_CORRELATION']=['PASS',.2,.5]
   self.assertEqual(D.P.final_verdict(d,.3,.3,[[2022,1],[2023,1]])['status'],'READY')
   d['checks']['LOW_SHARPE'][0]='FAIL'
   self.assertIn('LOW_SHARPE',D.P.final_verdict(d,.3,.3,[[2022,1],[2023,1]])['fails'])
  finally:D.P.set_profile(old)
 def test_worker_pc_requires_fresh_complete_sc_and_nonred_detail(self):
  m=object.__new__(M.SmartMachine);m.clock=lambda:1000000;m.results={};m.settings={'region':'USA'};m.runs=self.root;m._request_check=lambda *a:None
  from sc_refresh import pool_fingerprint
  pool={'updated':1000000,'alphas':{'submitted':{'region':'USA'}}};(self.root/'_submitted_meta.json').write_text(json.dumps(pool))
  detail={'sharpe':2.2,'fitness':2.1,'mode':'FULL','status':'UNSUBMITTED','color':None,'checks':{k:['PASS',2,1] for k in D.P.REQUIRED_CHECKS}}
  sc={'done':True,'value':.3,'finished':D.stamp(1000000),'expected':1,'pool_fingerprint':pool_fingerprint(pool,'USA'),'local':{'compared':1,'unfetched':0,'uncomparable':0}}
  m.state={'checks':{'detail:a':{'done':True,'value':detail,'finished':D.stamp(1000000)},'sc_local:a':sc}}
  self.assertTrue(m._pc_ready('a')[0])
  detail['color']='RED';self.assertFalse(m._pc_ready('a')[0]);detail['color']=None
  sc['local']['uncomparable']=1;self.assertFalse(m._pc_ready('a')[0]);self.assertIsNone(sc['value'])
 def test_heartbeat_small_future_skew_does_not_false_alarm(self):
  fixture=fixtures.DeliveryTests();fixture.setUp();live=fixture.prepare_run();heartbeat=fixture.root/'30_runs/smart_x/watchdog_heartbeat.json'
  for offset,healthy in [(5,True),(61,False),(-601,False)]:
   heartbeat.write_text(json.dumps({'ts':fixture.now+offset}))
   report=D.tick(fixture.root,['x'],lambda _:live,lambda *a:True,fixture.now)
   self.assertEqual(report['health'][0]['watchdog_ok'],healthy)
 def test_completed_pc_cannot_bypass_final_sc_binding_or_freshness(self):
  fixture=fixtures.DeliveryTests();fixture.setUp();row,state,live=fixture.sample();now=fixture.now
  m=object.__new__(M.SmartMachine);m.state=state;m.runs=fixture.root;m.settings={'region':'USA'};m.clock=lambda:now
  detail=state['checks']['detail:a']['value'];detail.update(status='UNSUBMITTED',color=None)
  from sc_refresh import pool_fingerprint
  pool={'updated':now,'alphas':{'submitted':{'region':'USA'}}};path=fixture.root/'_submitted_meta.json';path.write_text(json.dumps(pool))
  sc=state['checks']['sc_local:a'];sc.update(expected=1,pool_fingerprint=pool_fingerprint(pool,'USA'));sc['local']={'compared':1,'unfetched':0,'uncomparable':0}
  family={'final_rows':{'a':{}}}
  self.assertEqual(m._final_verdicts(family)['a']['status'],'READY')
  for field,value in [('pool_fingerprint','wrong'),('finished',D.stamp(now-21601))]:
   prior=sc[field];sc[field]=value;self.assertNotEqual(m._final_verdicts(family)['a']['status'],'READY');sc[field]=prior
  pool['updated']=now-1801;path.write_text(json.dumps(pool));self.assertNotEqual(m._final_verdicts(family)['a']['status'],'READY')
 def test_platform_self_pass_cannot_override_high_local_sc(self):
  fixture=fixtures.DeliveryTests();fixture.setUp();row,state,live=fixture.sample();detail=state['checks']['detail:a']['value'];detail['checks']['SELF_CORRELATION']=['PASS',.2,.7]
  self.assertIn('SELF_CORRELATION',D.P.final_verdict(detail,.3,.8,[[2022,1],[2023,1]])['fails'])
if __name__=='__main__':unittest.main()
