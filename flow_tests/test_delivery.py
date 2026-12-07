import copy,json,sys,tempfile,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import delivery_watch as D
class DeliveryTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp(prefix='brain-delivery-test-'));self.now=time.time()
 def sample(self):
  detail={'mode':'FULL','code':'rank(f)','sharpe':2.2,'fitness':2.1,'turnover':.2,'margin_bp':15,'long':1500,'short':1500,'settings':{'region':'USA','simulationMode':'FULL'},'checks':{k:['PASS',2,1] for k in D.P.REQUIRED_CHECKS}}
  detail['checks']['LOW_2Y_SHARPE']=['PASS',2,1.58]
  def c(v,**kw):return dict(done=True,value=v,finished=D.stamp(self.now),**kw)
  state={'checks':{'detail:a':c(detail),'pc:a':c(.4),'sc_local:a':c(.3,local={'compared':80,'unfetched':0}),'yearly:a':c([['2022',2],['2023',2]])}}
  row={'alpha':'a','expr':'rank(f)','settings':detail['settings'],'family':'f','dataset':'d','field':'f'}
  live={'id':'a','color':None,'status':'UNSUBMITTED','settings':detail['settings'],'regular':{'code':'rank(f)'},'is':{'sharpe':2.2,'fitness':2.1,'turnover':.2,'margin':.0015,'longCount':1500,'shortCount':1500,'checks':[dict(name=k,result=v[0],value=v[1],limit=v[2]) for k,v in detail['checks'].items()]}}
  return row,state,live
 def test_pass_requires_live_detail(self):
  r,s,l=self.sample();self.assertFalse(D.assess(r,s,None,self.now)['ready']);self.assertTrue(D.assess(r,s,l,self.now)['ready'])
 def test_missing_pc_and_old_submittable_never_ready(self):
  r,s,l=self.sample();r['submittable']=True;s['checks']['pc:a']['value']=None
  self.assertFalse(D.assess(r,s,l,self.now)['ready'])
 def test_red_and_submitted_excluded(self):
  for k,v in [('color','RED'),('status','ACTIVE')]:
   r,s,l=self.sample();l[k]=v;self.assertFalse(D.assess(r,s,l,self.now)['ready'])
 def test_fail_or_pending_basic_excluded(self):
  for v in ['FAIL','PENDING']:
   r,s,l=self.sample();l['is']['checks'][0]['result']=v;self.assertFalse(D.assess(r,s,l,self.now)['ready'])
 def test_incomplete_stale_nonfinite_sc_excluded(self):
  for change in [{'value':float('nan')},{'local':{'compared':80,'unfetched':1}},{'finished':D.stamp(self.now-90000)}]:
   r,s,l=self.sample();s['checks']['sc_local:a'].update(change);self.assertFalse(D.assess(r,s,l,self.now)['ready'])
 def test_changed_settings_excluded(self):
  r,s,l=self.sample();l=copy.deepcopy(l);l['settings']['decay']=20;self.assertFalse(D.assess(r,s,l,self.now)['ready'])
 def test_double_two_boundary_and_below_each_metric(self):
  import delivery_quality as Q
  for sh,fit,meets in [(2,2,True),(1.999,2,True),(2,1.999,True),(1.58,1,True),(1.579,1,False),(3,.6,False)]:
   self.assertEqual(Q.evaluate({'sharpe':sh,'fitness':fit})['meets'],meets)
 def test_standard_ra_can_be_ready_without_double_two(self):
  r,s,l=self.sample();l['is'].update(sharpe=1.58,fitness=1.0)
  result=D.assess(r,s,l,self.now)
  self.assertTrue(result['ready']);self.assertFalse(result['quality']['preferred'])
 def test_purple_turnover_band_is_tuning_goal_not_universal_gate(self):
  r,s,l=self.sample();l['color']='PURPLE';l['is']['turnover']=.35
  result=D.assess(r,s,l,self.now)
  self.assertTrue(result['ready']);self.assertEqual(result['tuning_focus'],'TURNOVER_15_30')
 def test_quality_alone_does_not_waive_correlation_checks(self):
  r,s,l=self.sample();s['checks']['pc:a']['value']=None;s['checks']['sc_local:a']['value']=None
  self.assertFalse(D.assess(r,s,l,self.now)['ready'])
 def test_live_low_fitness_overrides_cached_high(self):
  r,s,l=self.sample();l['is']['fitness']=.6
  result=D.assess(r,s,l,self.now)
  self.assertFalse(result['ready']);self.assertEqual(result['metrics']['fitness'],.6)
 def test_live_missing_fitness_is_unknown_not_cached_pass(self):
  r,s,l=self.sample();del l['is']['fitness']
  self.assertFalse(D.assess(r,s,l,self.now)['ready'])
 def test_all_profiles_cannot_waive_delivery_quality(self):
  old=copy.deepcopy(D.P.PROFILE)
  try:
   for profile in D.P.PROFILES:
    D.P.set_profile(profile);r,s,l=self.sample();d=s['checks']['detail:a']['value'];d['fitness']=.6
    d['checks']['POWER_POOL_CORRELATION']=['PASS',.3,.5]
    self.assertNotEqual(D.P.final_verdict(d,.4,.3,[[2022,2],[2023,2]])['status'],'READY')
  finally:D.P.set_profile(old)
 def test_nonfinite_delivery_metrics_are_pending(self):
  r,s,l=self.sample();d=s['checks']['detail:a']['value']
  for value in (None,float('nan'),float('inf'),True):
   d['fitness']=value
   result=D.P.final_verdict(d,.4,.3,[[2022,2],[2023,2]])
   self.assertEqual(result['status'],'PENDING')
 def test_low_quality_retained_for_research_without_sc_recovery(self):
  live=self.prepare_run();live['is']['fitness']=.6;calls=[]
  out=D.tick(self.root,['x'],lambda _:live,lambda *a:True,self.now,sc_refresh=lambda *a:calls.append(a),sc_pool=lambda:{'alphas':{'new':{'region':'USA'}}})
  self.assertFalse(calls);self.assertFalse(out['ready']);self.assertFalse(out['candidates'])
  self.assertEqual(len(out['all_assessed']),1);self.assertEqual(out['research_pool'][0]['alpha'],'a')
  self.assertTrue((self.root/'50_delivery/待调优研究池.md').exists())
 def test_known_fail_never_enters_preferred_watchlist(self):
  live=self.prepare_run();live['is']['checks'][0]['result']='FAIL'
  out=D.tick(self.root,['x'],lambda _:live,lambda *a:True,self.now)
  self.assertEqual(out['preferred_watchlist'],[]);self.assertFalse(out['ready'])
 def test_notification_persistent_dedupe_and_failed_retry(self):
  sent=[];p=self.root/'notify.json'
  self.assertFalse(D.notify_once(p,'k','t','m',lambda *a:False,self.now))
  self.assertTrue(D.notify_once(p,'k','t','m',lambda *a:sent.append(a) or True,self.now+3601))
  self.assertFalse(D.notify_once(p,'k','t','m',lambda *a:sent.append(a) or True,self.now+3602))
  self.assertEqual(len(sent),1)
 def test_experience_is_idempotent_and_only_full(self):
  p=self.root/'30_runs/wave_sm_x';p.mkdir(parents=True)
  records=[{'job':'j','alpha':'a','mode':'FULL','status':'OK','sharpe':1.8},{'job':'q','alpha':'b','mode':'QUICK','status':'OK','sharpe':3}]
  (p/'results.jsonl').write_text('\n'.join(json.dumps(r) for r in records))
  base=self.root/'out'
  a=D.summarize_results(self.root,'x',base,self.now);D.summarize_results(self.root,'x',base,self.now+1)
  self.assertEqual(a['full_results'],1);self.assertEqual(len(list((base/'experience').glob('*.json'))),1)
 def test_bad_json_not_overwrite_previous_report(self):
  p=self.root/'30_runs/smart_x';p.mkdir(parents=True);(p/'state.json').write_text('{')
  o=self.root/'50_delivery/自动候选清单.md';o.parent.mkdir();o.write_text('previous')
  with self.assertRaises(ValueError):D.tick(self.root,['x'],live_fetch=None,sender=lambda *a:True,now=self.now)
  self.assertEqual(o.read_text(),'previous')
 def prepare_run(self,fail=False):
  row,state,live=self.sample();run=self.root/'30_runs/smart_x';run.mkdir(parents=True)
  state['checks']['sc_local:a']['finished']=D.stamp(self.now-120)
  if fail:live['is']['checks'][0]['result']='FAIL'
  (run/'state.json').write_text(json.dumps(state));(run/'candidates.jsonl').write_text(json.dumps(row)+'\n');(run/'watchdog_heartbeat.json').write_text(json.dumps({'ts':self.now}))
  (self.root/'30_runs/_submitted_meta.json').write_text(json.dumps({'alphas':{'new':{'region':'USA','submitted':D.stamp(self.now-60)}}}))
  return live
 def test_pool_change_calls_local_sc_instead_of_permanent_notice(self):
  live=self.prepare_run();calls=[]
  def recalc(aid,region):
   calls.append((aid,region));return {'status':'DONE','value':.31,'finished':D.stamp(self.now),'at':self.now,'pool_fingerprint':pool_fingerprint(pool,region),'expected':1,'local':{'compared':1,'unfetched':0}}
  from sc_refresh import pool_fingerprint
  pool={'alphas':{'new':{'region':'USA'}}}
  out=D.tick(self.root,['x'],lambda _:live,lambda *a:True,self.now,sc_refresh=recalc,sc_pool=lambda:pool)
  self.assertEqual(calls,[('a','USA')]);self.assertEqual(len(out['ready']),1);self.assertEqual(out['ready'][0]['sc'],.31)
 def test_basic_failure_never_triggers_sc(self):
  live=self.prepare_run(True);calls=[]
  D.tick(self.root,['x'],lambda _:live,lambda *a:True,self.now,sc_refresh=lambda *a:calls.append(a))
  self.assertFalse(calls)
 def test_old_worker_sc_never_substitutes_for_current_pool_bound_result(self):
  live=self.prepare_run();pool={'alphas':{'new':{'region':'USA'}}}
  out=D.tick(self.root,['x'],lambda _:live,lambda *a:True,self.now,sc_refresh=lambda *a:{'status':'WAIT_DATA'},sc_pool=lambda:pool)
  self.assertFalse(out['ready'])
 def test_cached_done_does_not_starve_next_candidate(self):
  live=self.prepare_run();run=self.root/'30_runs/smart_x';s=json.loads((run/'state.json').read_text());row=json.loads((run/'candidates.jsonl').read_text());other=dict(row,alpha='b')
  for k,v in list(s['checks'].items()):s['checks'][k.replace(':a',':b')]=copy.deepcopy(v)
  (run/'state.json').write_text(json.dumps(s));(run/'candidates.jsonl').write_text(json.dumps(row)+'\n'+json.dumps(other)+'\n')
  pool={'alphas':{'new':{'region':'USA'}}};cached={};calls=[]
  from sc_refresh import pool_fingerprint
  def calc(aid,region):
   calls.append(aid);cached[aid]={'status':'DONE','value':.3,'finished':D.stamp(self.now),'at':self.now,'pool_fingerprint':pool_fingerprint(pool,region),'expected':1,'local':{'compared':1,'unfetched':0}};return cached[aid]
  def live_fetch(aid):return dict(live,id=aid)
  first=D.tick(self.root,['x'],live_fetch,lambda *a:True,self.now,sc_refresh=calc,sc_pool=lambda:pool,sc_cached=lambda aid,region:cached.get(aid))
  self.assertEqual(len(first['ready']),1)
  D.tick(self.root,['x'],live_fetch,lambda *a:True,self.now+60,sc_refresh=calc,sc_pool=lambda:pool,sc_cached=lambda aid,region:cached.get(aid))
  self.assertEqual(calls,['a','b'])
 def test_completed_sc_gets_priority_without_starving_oldest(self):
  live=self.prepare_run();run=self.root/'30_runs/smart_x';row=json.loads((run/'candidates.jsonl').read_text())
  (run/'candidates.jsonl').write_text('\n'.join(json.dumps(dict(row,alpha=a)) for a in ['a','b','c']))
  pool={'alphas':{'submitted':{'region':'USA'}}}
  from sc_refresh import pool_fingerprint
  complete={'status':'DONE','value':.3,'at':self.now,'finished':D.stamp(self.now),'expected':1,'pool_fingerprint':pool_fingerprint(pool,'USA'),'local':{'compared':1,'unfetched':0,'uncomparable':0}}
  calls=[]
  def fetch(a):calls.append(a);return dict(live,id=a)
  D.tick(self.root,['x'],fetch,lambda *a:True,self.now,sc_refresh=lambda *a:{},sc_pool=lambda:pool,sc_cached=lambda a,r:complete if a=='c' else {})
  self.assertEqual(calls,['a','c'])

if __name__=='__main__':unittest.main()
