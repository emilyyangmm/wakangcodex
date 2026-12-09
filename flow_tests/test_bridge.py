import copy,json,tempfile,time,unittest
from pathlib import Path
from research_flow.store import Store,encode
from research_flow.bridge import Bridge,Blocked,job_key

class Platform:
 def field(self,name,settings):return {'id':name,'type':'MATRIX','dataset':{'id':'ds'},'alphaCount':0,'description':'daily relative score'}
 def operators(self):return [{'name':n,'scope':['REGULAR']} for n in ['rank','ts_delta','ts_mean','reverse']]
 def detail(self,aid):return {'id':aid,'color':None}
class Reviewer:
 def complete(self,*args,**kwargs):return {'transport_verified':True,'data':{'approve':True,'checks':{k:True for k in ['metadata','mechanism','rules','dedup','forum']},'blocking_issues':[],'note':'Verified scoped simulation only'}}
class BridgeTests(unittest.TestCase):
 def test_verified_platform_incumbent_is_reused_not_resimulated(self):
  task=self.s.task(self.tid);record={'historical_source':True,'settings':self.settings,'base':{'alpha':'old','expr':'rank(f)','mode':'FULL','status':'OK','sharpe':1.4,'fitness':1.3}}
  p=self.root/'historical-source.json';p.write_text(encode(record));eid=self.s.add_evidence(p)
  with self.s.con:self.s.con.execute('UPDATE tasks SET payload=?,evidence=? WHERE id=?',(encode(dict(task['payload'],historical_source=True,source_evidence=eid)),encode(task['evidence']+[eid]),self.tid))
  self.bridge.platform.detail=lambda aid:{'id':aid,'color':None,'status':'UNSUBMITTED','settings':self.settings,'regular':{'code':'rank(f)'},'is':{'sharpe':1.4,'fitness':1.3,'turnover':.2,'checks':[]}}
  m=self.bridge.prepare(self.tid)
  self.assertEqual(len(m['new']),1);self.assertEqual(len(m['reused']),1)
  self.assertEqual(m['reused'][0]['historical']['result']['alpha'],'old')
  self.assertIn('live_verification',m['reused'][0]['historical'])
  self.bridge._save(self.tid,'COMPLETED',m)
  variant=m['new'][0];wave=self.root/'30_runs/wave_sm_opt';wave.mkdir(exist_ok=True)
  (wave/'jobs.jsonl').write_text(encode({'job':'new','jobkey':variant['jobkey'],'settings':variant['settings'],'case':{'expr':variant['expr']}})+'\n')
  (wave/'results.jsonl').write_text(encode({'job':'new','jobkey':variant['jobkey'],'status':'OK','alpha':'new','mode':'FULL','sharpe':1.3,'fitness':1.1,'turnover':.2})+'\n')
  self.bridge.reconcile()
  feedback=self.s.con.execute('SELECT evidence FROM bridge_feedback').fetchone()
  self.assertIsNotNone(feedback)
 def setUp(self):
  self.root=Path(tempfile.mkdtemp(prefix='brain-bridge-'));self.s=Store(self.root/'flow.sqlite',self.root);self.addCleanup(self.s.con.close);self.now=time.time()
  self.settings={'instrumentType':'EQUITY','region':'USA','universe':'TOP3000','delay':1,'decay':4,'neutralization':'SUBINDUSTRY','truncation':.08,'maxTrade':'ON','simulationMode':'FULL','language':'FASTEXPR'}
  run=self.root/'30_runs/smart_opt';(run/'ai').mkdir(parents=True)
  (run/'plan.json').write_text(encode({'settings':dict(self.settings,simulationMode='QUICK'),'daily_cap':400}))
  (run/'state.json').write_text(encode({'ai':{'paused':False,'exclude_fields':{},'skip_datasets':{}},'pending':[],'inflight':{},'counters':{'paid':{}},'families':{}}))
  (self.root/'总纲.md').write_text('| U1 | 人工提交 |')
  self.tid=self.proposal();self.bridge=Bridge(self.s,Platform(),Reviewer(),{'enabled':True,'target_plan':'opt'},clock=lambda:self.now,forum_compare=lambda *a:{'decision':'NO_LOCAL_MATCH','scope':'local only'})
 def proposal(self,key='one',expr='ts_delta(f,5)'):
  p=self.root/(key+'-source.json');p.write_text('{}');eid=self.s.add_evidence(p)
  tid=self.s.add_task(key,'depth','USA/TOP3000/1/ds/f',{'dataset':'ds','field':'f','settings':self.settings,'source_evidence':eid})
  t=self.s.claim('research-x',task_id=tid)
  result={'summary':'test proposal, no performance claim','kind':'UNSIMULATED_RESEARCH_PROPOSAL','claims_tested':False,'hypothesis':'relative change contains information','proposal':{'baseline_expr':'rank(f)','variants':[{'expr':expr,'fields':['f'],'mechanism':'relative change','changed_axis':'time transformation','falsification':'no stable signal'}]}}
  d=self.root/'30_runs/research_flow/rounds'/f'{tid}-x';d.mkdir(parents=True)
  a={'approve':True,'checks':{'evidence':True,'scope':True,'rules':True},'note':'research only'}
  data={'input.json':{'all':'rules'},'research.json':result,'audit_input.json':{'research':result},'audit.json':a}
  ids=[eid]
  for name,v in data.items():
   q=d/name;q.write_text(encode(v));ids.append(self.s.add_evidence(q))
  self.s.finish(tid,'research-x',result,ids,claim_token=t['claim_token']);self.s.review(tid,'audit-x',True,a['note'],a['checks'])
  (d/'round.json').write_text(encode({'task_id':tid,'state':'APPROVED','live_verified':True,'researcher':'research-x','reviewer':'audit-x'}))
  return tid
 def test_shared_operators_get_independent_review_with_actual_formula(self):
  observed=[]
  self.bridge.forum_compare=lambda *a:{'decision':'REVIEW_SIMILARITY','scope':'local only','matches':[{'match':'SIMILAR_OPERATORS','matched_formula':'ts_delta(other_field,20)','url':'https://example.com/post','evidence_digest':'source-hash'}]}
  class Capture(Reviewer):
   def complete(self,system,prompt,*a):observed.append(json.loads(prompt));return super().complete(system,prompt,*a)
  self.bridge.reviewer=Capture();self.assertEqual(self.bridge.publish(self.tid)['state'],'QUEUED')
  self.assertEqual(observed[0]['new'][0]['forum']['matches'][0]['matched_formula'],'ts_delta(other_field,20)')
 def test_confirmed_forum_structural_copy_still_blocked(self):
  self.bridge.forum_compare=lambda *a:{'decision':'AVOID_COPY','matches':[{'match':'STRUCTURAL_MATCH','matched_formula':'rank(f)'}]}
  with self.assertRaises(Blocked) as caught:self.bridge.publish(self.tid)
  self.assertEqual(caught.exception.code,'FORUM')
 def test_execution_review_includes_exact_measured_baseline_failure(self):
  t=self.s.task(self.tid);source=self.root/'measured-source.json';source.write_text(encode({'settings':self.settings,'base':{'alpha':'known','expr':'rank(f)','mode':'FULL','status':'OK','sharpe':3.4,'fitness':2.41,'checks':[{'name':'LOW_SUB_UNIVERSE_SHARPE','result':'FAIL','value':1.46,'limit':1.47}]}}));eid=self.s.add_evidence(source)
  with self.s.con:self.s.con.execute('UPDATE tasks SET payload=?,evidence=? WHERE id=?',(encode(dict(t['payload'],source_evidence=eid)),encode(t['evidence']+[eid]),self.tid))
  manifest=self.bridge.prepare(self.tid)
  self.assertEqual(manifest['source_baseline']['checks'][0]['value'],1.46)
  self.assertEqual(manifest['source_baseline']['checks'][0]['limit'],1.47)
  self.assertEqual(manifest['source_baseline']['source_evidence'],eid)
 def test_null_legacy_checks_remain_unknown_without_crashing(self):
  t=self.s.task(self.tid);source=self.root/'null-checks.json';source.write_text(encode({'settings':self.settings,'base':{'expr':'rank(f)','checks':None}}));eid=self.s.add_evidence(source)
  with self.s.con:self.s.con.execute('UPDATE tasks SET payload=?,evidence=? WHERE id=?',(encode(dict(t['payload'],source_evidence=eid)),encode(t['evidence']+[eid]),self.tid))
  manifest=self.bridge.prepare(self.tid)
  self.assertEqual(manifest['source_baseline']['checks'],[])
 def test_execution_reviewer_receives_program_verification_evidence(self):
  observed=[]
  class Capture(Reviewer):
   def complete(self,system,prompt,*a):
    observed.append(json.loads(prompt));return super().complete(system,prompt,*a)
  self.bridge.reviewer=Capture();self.bridge.publish(self.tid)
  packet=observed[0];proof=packet['program_verification']
  self.assertEqual(proof['operators_live_regular'],['rank','ts_delta'])
  self.assertEqual(proof['live_fields_exact_match'],['f'])
  self.assertEqual(len(proof['local_history_dedup']['new_keys']),2)
  self.assertFalse(proof['economic_mechanism_proven'])
  self.s.check_evidence([proof['evidence']])
 def test_regular_research_can_use_more_than_eight_calls(self):
  expr='ts_mean('*10+'rank(f)'+',5)'*10
  tid=self.proposal('ra-complex',expr)
  self.assertEqual(self.bridge.publish(tid)['state'],'QUEUED')
 def test_trade_when_allowed_when_live_platform_confirms(self):
  tid=self.proposal('event','trade_when(rank(f)>0.5,rank(f),-1)')
  self.bridge.platform.operators=lambda:[{'name':n,'scope':['REGULAR']} for n in ('rank','trade_when')]
  self.assertEqual(self.bridge.publish(tid)['state'],'QUEUED')
 def test_trade_when_unavailable_live_still_blocked(self):
  tid=self.proposal('unavailable','trade_when(rank(f)>0.5,rank(f),-1)')
  with self.assertRaises(Blocked) as error:self.bridge.prepare(tid)
  self.assertEqual(error.exception.code,'OPERATOR')
 def test_publish_verified_full_directive(self):
  out=self.bridge.publish(self.tid)
  self.assertEqual(out['state'],'QUEUED');p=self.root/'30_runs/smart_opt/ai/directives.jsonl';lines=p.read_text().splitlines();self.assertEqual(len(lines),1)
  d=json.loads(lines[0]);self.assertEqual(d['settings']['simulationMode'],'FULL');self.assertEqual(d['op'],'inject');self.assertEqual(len(d['exprs']),2)
 def test_repeat_publish_is_idempotent(self):
  self.bridge.publish(self.tid);self.bridge.publish(self.tid)
  self.assertEqual(len((self.root/'30_runs/smart_opt/ai/directives.jsonl').read_text().splitlines()),1)
 def test_recover_after_append_before_state_commit(self):
  self.bridge.publish(self.tid)
  with self.s.con:self.s.con.execute("UPDATE simulation_handoffs SET state='PREPARED'")
  self.bridge.publish(self.tid);self.assertEqual(len((self.root/'30_runs/smart_opt/ai/directives.jsonl').read_text().splitlines()),1)
 def test_rejected_task_never_queues(self):
  with self.s.con:self.s.con.execute("UPDATE tasks SET state='REJECTED' WHERE id=?",(self.tid,))
  with self.assertRaises(Blocked):self.bridge.publish(self.tid)
 def test_tampered_research_evidence_blocks(self):
  p=next((self.root/'30_runs/research_flow/rounds').glob('*/research.json'));p.write_text('{}')
  with self.assertRaises(Blocked):self.bridge.publish(self.tid)
 def test_fake_function_rejected(self):
  tid=self.proposal('fake','fake_function(f)')
  with self.assertRaises(Blocked):self.bridge.publish(tid)
 def test_hidden_undeclared_field_rejected(self):
  tid=self.proposal('hidden','ts_delta(f,5)+rank(secret_field)')
  with self.assertRaises(Blocked):self.bridge.publish(tid)
 def test_live_field_exact_id_and_type_required(self):
  self.bridge.platform.field=lambda n,s:{'id':'other','type':'MATRIX','dataset':{'id':'ds'}}
  with self.assertRaises(Blocked):self.bridge.publish(self.tid)
 def test_forum_copy_rejected(self):
  self.bridge.forum_compare=lambda *a:{'decision':'AVOID_COPY'}
  with self.assertRaises(Blocked):self.bridge.publish(self.tid)
 def test_new_group_input_is_verified_and_sent_to_execution_reviewer(self):
  tid=self.proposal('group-input','group_neutralize(f,industry)');original=self.bridge.platform.field
  self.bridge.platform.field=lambda name,st:dict(id=name,type='GROUP',region=st['region'],universe=st['universe'],delay=st['delay'],description='Industry grouping',dataset={'id':'pv1'}) if name=='industry' else original(name,st)
  ops=self.bridge.platform.operators();self.bridge.platform.operators=lambda:ops+[{'name':'group_neutralize','scope':['REGULAR']}]
  m=self.bridge.prepare(tid);variant=next(x for x in m['new'] if x['role']=='variant')
  self.assertEqual(variant['verified_group_inputs']['industry']['type'],'GROUP')
  self.assertNotIn('industry',m['metadata'])
  seen=[]
  def review(system,prompt,*args):seen.append(json.loads(prompt));return Reviewer().complete()
  self.bridge.reviewer.complete=review;self.bridge._execution_review(m)
  self.assertEqual(next(x for x in seen[0]['new'] if x['role']=='variant')['verified_group_inputs']['industry']['region'],'USA')
 def test_execution_review_rejects(self):
  self.bridge.reviewer.complete=lambda *a,**k:{'transport_verified':True,'data':{'approve':False,'note':'unresolved point in time'}}
  with self.assertRaises(Blocked):self.bridge.publish(self.tid)
 def test_execution_rejection_reports_actual_blockers_for_repair(self):
  self.bridge.reviewer.complete=lambda *a,**k:{'transport_verified':True,'data':{'approve':False,'checks':{'mechanism':False},'blocking_issues':['denominator zero risk must be handled'],'note':'general review summary'}}
  with self.assertRaises(Blocked) as ctx:self.bridge.publish(self.tid)
  self.assertIn('denominator zero risk',str(ctx.exception))
 def test_no_quota_means_wait_without_queue(self):
  p=self.root/'30_runs/smart_opt/state.json';d=json.loads(p.read_text());day=self.bridge.quota_day();d['counters']['paid'][day]=400;p.write_text(encode(d))
  with self.assertRaises(Blocked) as ctx:self.bridge.publish(self.tid)
  self.assertEqual(ctx.exception.code,'WAIT_BUDGET');self.assertFalse((p.parent/'ai/directives.jsonl').exists())
 def test_pause_respected(self):
  self.s.pause(True)
  with self.assertRaises(Blocked):self.bridge.publish(self.tid)
 def test_existing_full_jobs_reused_without_post(self):
  w=self.root/'30_runs/wave_old';w.mkdir(parents=True);jobs=[];results=[]
  for i,e in enumerate(['rank(f)','ts_delta(f,5)']):
   k=job_key(e,self.settings);jobs.append({'job':str(i),'jobkey':k,'settings':self.settings,'case':{'expr':e}});results.append({'job':str(i),'jobkey':k,'status':'OK','alpha':'a'+str(i),'sharpe':1.4,'fitness':.9})
  (w/'jobs.jsonl').write_text('\n'.join(encode(j) for j in jobs)+'\n');(w/'results.jsonl').write_text('\n'.join(encode(j) for j in results)+'\n')
  out=self.bridge.publish(self.tid);self.assertEqual(out['state'],'REUSED');self.assertFalse((self.root/'30_runs/smart_opt/ai/directives.jsonl').exists())
 def test_prepared_job_rows_without_submission_are_only_accepted(self):
  self.bridge.publish(self.tid);manifest=self.bridge.handoff(self.tid)['manifest']
  wave=self.root/'30_runs/wave_sm_opt';wave.mkdir(parents=True,exist_ok=True)
  jobs=[{'job':'pending-'+str(i),'jobkey':c['jobkey'],'settings':manifest['settings'],'case':{'expr':c['expr']}} for i,c in enumerate(manifest['new'])]
  (wave/'jobs.jsonl').write_text('\n'.join(encode(j) for j in jobs)+'\n')
  self.bridge.reconcile();self.assertEqual(self.bridge.handoff(self.tid)['state'],'ACCEPTED')
 def test_missing_results_are_not_success(self):
  self.bridge.publish(self.tid);self.bridge.reconcile();out=self.bridge.handoff(self.tid);self.assertNotEqual(out['state'],'COMPLETED')
 def write_results(self,manifest):
  w=self.root/'30_runs/wave_sm_opt';w.mkdir(parents=True,exist_ok=True);jobs=[];results=[]
  for i,c in enumerate(manifest['new']+manifest['reused']):
   jobs.append({'job':'j'+str(i),'jobkey':c['jobkey'],'settings':manifest['settings'],'case':{'expr':c['expr']}})
   results.append({'job':'j'+str(i),'jobkey':c['jobkey'],'status':'OK','alpha':'a'+str(i),'sharpe':1.7+i*.1,'fitness':1.1+i*.1})
  (w/'jobs.jsonl').write_text('\n'.join(encode(j) for j in jobs)+'\n');(w/'results.jsonl').write_text('\n'.join(encode(j) for j in results)+'\n')
 def test_prepared_before_append_survives_reconcile(self):
  m=self.bridge.prepare(self.tid);self.bridge._save(self.tid,'PREPARED',m)
  self.bridge.reconcile();self.assertEqual(self.bridge.handoff(self.tid)['state'],'PREPARED')
  self.assertEqual(self.bridge.publish(self.tid)['state'],'QUEUED')
 def test_partial_incumbent_settings_merge_actual_record_scope(self):
  t=self.s.task(self.tid);source=self.root/'partial-incumbent.json';source.write_text(encode({'base':{'expr':'rank(f)','settings':{'simulationMode':'FULL','decay':4}},'settings':self.settings}))
  eid=self.s.add_evidence(source)
  with self.s.con:self.s.con.execute('UPDATE tasks SET payload=?,evidence=? WHERE id=?',(encode(dict(t['payload'],signal_amplification=True,source_evidence=eid)),encode(t['evidence']+[eid]),self.tid))
  self.assertEqual(self.bridge.publish(self.tid)['state'],'QUEUED')
 def test_signal_feedback_keeps_stronger_incumbent_beyond_old_two_round_limit(self):
  with self.s.con:
   t=self.s.task(self.tid)
   source=self.root/'incumbent.json';source.write_text(encode({'base':{'expr':'rank(f)'},'settings':self.settings}))
   eid=self.s.add_evidence(source)
   p=dict(t['payload'],bridge_generation=2,stagnant_rounds=1,source_evidence=eid)
   self.s.con.execute('UPDATE tasks SET payload=?,evidence=? WHERE id=?',(encode(p),encode(t['evidence']+[eid]),self.tid))
  h=self.bridge.publish(self.tid);self.write_results(h['manifest'])
  path=self.root/'30_runs/wave_sm_opt/results.jsonl';rows=[json.loads(x) for x in path.read_text().splitlines()]
  control=next(x['jobkey'] for x in h['manifest']['new']+h['manifest']['reused'] if x['role']=='control')
  for r in rows:r.update(sharpe=1.9 if r['jobkey']==control else 1.3,fitness=1.8 if r['jobkey']==control else .9)
  path.write_text('\n'.join(encode(x) for x in rows)+'\n');self.bridge.reconcile()
  child=self.s.con.execute('SELECT task FROM bridge_feedback').fetchone()[0];self.assertIsNotNone(child)
  next_task=self.s.task(child);self.assertEqual(next_task['payload']['bridge_generation'],3)
  self.assertTrue(next_task['payload']['signal_amplification']);self.assertIn('同式单设置',next_task['payload']['goal']);self.assertIn('不重复已有窗口',next_task['payload']['goal'])
  eid=next_task['payload']['source_evidence'];p=self.s.con.execute('select path from evidence where id=?',(eid,)).fetchone()[0]
  self.assertEqual(json.loads(Path(p).read_text())['base']['expr'],'rank(f)')
  self.assertNotEqual(next_task['direction'],self.s.task(self.tid)['direction'])
 def test_completed_feedback_recovers_after_crash(self):
  h=self.bridge.publish(self.tid);self.write_results(h['manifest'])
  original=self.bridge._feedback;self.bridge._feedback=lambda h:(_ for _ in ()).throw(RuntimeError('crash'))
  with self.assertRaises(RuntimeError):self.bridge.reconcile()
  self.bridge._feedback=original;self.bridge.reconcile()
  self.assertEqual(self.s.con.execute('SELECT count(*) FROM bridge_feedback').fetchone()[0],1)
 def test_feedback_repeat_counts_round_once(self):
  h=self.bridge.publish(self.tid);self.write_results(h['manifest']);self.bridge.reconcile();h=self.bridge.handoff(self.tid)
  self.bridge._feedback(h);self.bridge._feedback(h)
  self.assertEqual(self.s.con.execute('SELECT count(*) FROM bridge_feedback').fetchone()[0],1)
  self.assertEqual(self.s.con.execute('SELECT count(*) FROM tasks WHERE key LIKE "bridge-feedback:%"').fetchone()[0],1)
 def test_prepared_across_day_uses_actual_queue_day(self):
  m=self.bridge.prepare(self.tid);self.bridge._save(self.tid,'PREPARED',m)
  with self.s.con:self.s.con.execute('UPDATE simulation_handoffs SET day="yesterday"')
  h=self.bridge.publish(self.tid);self.assertEqual(h['day'],self.bridge.quota_day())
 def test_prepared_reserves_daily_budget(self):
  tid=self.proposal('reserve','ts_delta(f,7)');m=self.bridge.prepare(tid);self.bridge._save(tid,'PREPARED',m)
  self.bridge.config['max_daily_jobs']=2
  with self.assertRaises(Blocked) as ctx:self.bridge.publish(self.tid)
  self.assertEqual(ctx.exception.code,'WAIT_DAILY_BRIDGE_LIMIT')
 def test_unapplied_outbox_counts_backpressure(self):
  self.bridge.publish(self.tid);tid=self.proposal('second','ts_delta(f,7)');self.bridge.config['max_pending']=3
  with self.assertRaises(Blocked) as ctx:self.bridge.publish(tid)
  self.assertEqual(ctx.exception.code,'WAIT_QUEUE')
 def test_reused_control_keeps_variant_role(self):
  w=self.root/'30_runs/wave_old';w.mkdir(parents=True);key=job_key('rank(f)',self.settings)
  (w/'jobs.jsonl').write_text(encode({'job':'b','jobkey':key,'settings':self.settings,'case':{'expr':'rank(f)'}})+'\n')
  (w/'results.jsonl').write_text(encode({'job':'b','jobkey':key,'status':'OK','alpha':'b','sharpe':1.5,'fitness':1.1})+'\n')
  h=self.bridge.publish(self.tid);self.assertEqual(h['directive']['case_roles'],['variant']);self.assertEqual(h['directive']['baseline_expr'],'rank(f)')
 def test_rules_changed_during_review_block_append(self):
  original=self.bridge.reviewer.complete
  def change(*a,**k):
   reply=original(*a,**k);(self.root/'总纲.md').write_text('| U1 | changed |');return reply
  self.bridge.reviewer.complete=change
  with self.assertRaises(Blocked) as ctx:self.bridge.publish(self.tid)
  self.assertEqual(ctx.exception.code,'RULE_CHANGED');self.assertFalse((self.root/'30_runs/smart_opt/ai/directives.jsonl').exists())
 def test_feedback_transaction_recovers_without_double_cooling(self):
  h=self.bridge.publish(self.tid);self.write_results(h['manifest'])
  p=self.root/'30_runs/wave_sm_opt/results.jsonl';records=[json.loads(x) for x in p.read_text().splitlines()];records[-1].update(sharpe=1.3,fitness=.9);p.write_text('\n'.join(encode(r) for r in records)+'\n')
  original=self.s.event
  def crash(task,kind,*a,**kw):
   if kind=='simulation_feedback':raise RuntimeError('crash during transaction')
   return original(task,kind,*a,**kw)
  self.s.event=crash
  with self.assertRaises(RuntimeError):self.bridge.reconcile()
  self.assertEqual(self.s.con.execute('SELECT no_improvement FROM directions').fetchone()[0],0)
  self.s.event=original;self.bridge.reconcile();self.bridge.reconcile()
  self.assertEqual(self.s.con.execute('SELECT no_improvement FROM directions').fetchone()[0],1)
  self.assertEqual(self.s.con.execute('SELECT count(*) FROM bridge_feedback').fetchone()[0],1)
 def test_measured_cross_dataset_cap_is_only_allowed_as_verified_retained_group_dependency(self):
  expr="group_neutralize(rank(f),bucket(rank(cap),range='0.1,1,0.1'))"
  tid=self.proposal('cap-group','ts_mean('+expr+',5)');t=self.s.task(tid)
  source=self.root/'cap-base.json';source.write_text(encode({'settings':self.settings,'base':{'alpha':'measured','expr':expr,'status':'OK','mode':'FULL','sharpe':1.64,'fitness':1.59}}));eid=self.s.add_evidence(source)
  result=t['result'];result['proposal']['baseline_expr']=expr;result['proposal']['variants'][0]['fields']=['f','cap']
  with self.s.con:self.s.con.execute('UPDATE tasks SET payload=?,result=?,evidence=? WHERE id=?',(encode(dict(t['payload'],source_evidence=eid)),encode(result),encode(t['evidence']+[eid]),tid))
  # Rebind the authored proposal and independent audit fixture to its exact update.
  path=self.root/'30_runs/research_flow/rounds'/f'{tid}-x'
  for name in ['research.json','audit_input.json']:
   p=path/name;doc=json.loads(p.read_text())
   if name=='research.json':doc=result
   else:doc['research']=result
   p.write_text(encode(doc));self.s.add_evidence(p)
  ids=[eid]+[self.s.add_evidence(path/n) for n in ['input.json','research.json','audit_input.json','audit.json']]
  with self.s.con:self.s.con.execute('UPDATE tasks SET evidence=? WHERE id=?',(encode(ids),tid))
  original=self.bridge.platform.field
  self.bridge.platform.field=lambda f,st:dict(id='cap',type='MATRIX',dataset={'id':'pv1'},region=st['region'],universe=st['universe'],delay=st['delay']) if f=='cap' else original(f,st)
  self.bridge.platform.operators=lambda:[{'name':n,'scope':['REGULAR']} for n in ['rank','group_neutralize','bucket','ts_mean']]
  m=self.bridge.prepare(tid)
  self.assertIn('cap',m['metadata']);self.assertIn('cap',m['new'][0]['verified_group_dependencies'])
