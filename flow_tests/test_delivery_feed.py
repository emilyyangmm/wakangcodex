import hashlib,json,sqlite3,tempfile,unittest
from pathlib import Path
from research_flow.store import encode
from tools.jobkey import job_key
from tools.smart_policy import REQUIRED_CHECKS

class DeliveryFeedTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp(prefix='delivery-feed-'));p=self.root/'30_runs/research_flow';p.mkdir(parents=True)
  self.db=sqlite3.connect(p/'flow.sqlite');self.addCleanup(self.db.close)
  self.db.executescript('CREATE TABLE simulation_handoffs(id TEXT,task INTEGER,target_plan TEXT,state TEXT,manifest TEXT);CREATE TABLE bridge_feedback(handoff TEXT,evidence TEXT,task INTEGER,created REAL);CREATE TABLE evidence(id TEXT,path TEXT,digest TEXT,size INTEGER);')
  self.settings={'region':'USA','universe':'TOP3000','delay':1,'decay':8,'neutralization':'SUBINDUSTRY','truncation':.08,'simulationMode':'FULL'}
  self.expr='group_rank(ts_mean(score,20),industry)';key=job_key(self.expr,self.settings)
  self.manifest={'task_id':367,'target_plan':'p','dataset':'ds','field':'score','metadata':{'score':{'id':'score','dataset':{'id':'ds'}}},'settings':self.settings,'new':[{'expr':self.expr,'jobkey':key,'role':'variant'}],'reused':[]}
  self.result={'alpha':'good','expr':self.expr,'jobkey':key,'role':'variant','settings':self.settings,'mode':'FULL','status':'OK','sharpe':3.41,'fitness':2.55,'turnover':.2219,'checks':[{'name':n,'result':'PASS'} for n in REQUIRED_CHECKS]}
 def save(self,**changes):
  row=dict(self.result,**changes);body={'handoff':'h','results':[row]};p=self.root/'feedback.json';raw=encode(body).encode();p.write_bytes(raw)
  self.db.execute("INSERT INTO simulation_handoffs VALUES('h',367,'p','COMPLETED',?)",(encode(self.manifest),))
  self.db.execute("INSERT INTO bridge_feedback VALUES('h','e',NULL,1796428800)")
  self.db.execute("INSERT INTO evidence VALUES('e',?,?,?)",(str(p),hashlib.sha256(raw).hexdigest(),len(raw)));self.db.commit()
 def feed(self):
  from research_flow.delivery_feed import candidates
  return candidates(self.root,'p')
 def test_exact_proven_full_result_is_delivery_candidate_without_corr_claims(self):
  self.save();rows=self.feed();self.assertEqual(set(rows),{'good'})
  row=rows['good'];self.assertEqual(row['family'],'research_bridge:367');self.assertEqual(row['source_evidence'],'e')
  self.assertNotIn('sc',row);self.assertNotIn('pc',row);self.assertEqual(row['expr'],self.expr)
 def test_bad_hash_or_missing_evidence_fail_closed(self):
  self.save();(self.root/'feedback.json').write_text('{}');self.assertEqual(self.feed(),{})
  (self.root/'feedback.json').unlink();self.assertEqual(self.feed(),{})
 def test_nonfull_or_failed_required_check_fail_closed(self):
  self.save(mode='QUICK');self.assertEqual(self.feed(),{})
 def test_basic_fail_no_metric_exemption(self):
  checks=[{'name':n,'result':'FAIL' if n=='LOW_SUB_UNIVERSE_SHARPE' else 'PASS'} for n in REQUIRED_CHECKS]
  self.save(checks=checks);self.assertEqual(self.feed(),{})
 def test_missing_check_fail_closed(self):
  self.save(checks=self.result['checks'][:-1]);self.assertEqual(self.feed(),{})
 def test_settings_mismatch_fail_closed(self):
  self.save(settings=dict(self.settings,decay=9));self.assertEqual(self.feed(),{})
 def test_metadata_mismatch_fail_closed(self):
  self.manifest['metadata']['score']['dataset']['id']='other';self.save();self.assertEqual(self.feed(),{})
 def test_wrong_expression_key_fail_closed(self):
  self.save(expr='rank(score)');self.assertEqual(self.feed(),{})
 def test_red_and_rejected_excluded(self):
  self.save();p=self.root/'30_runs/user_marks';p.mkdir(parents=True)
  (p/'rejections.json').write_text(encode({'items':{'good':{'reason':'no'}}}));self.assertEqual(self.feed(),{})
 def test_no_database_returns_empty_without_creating_database(self):
  from research_flow.delivery_feed import candidates
  root=Path(tempfile.mkdtemp(prefix='no-delivery-db-'));self.assertEqual(candidates(root,'p'),{});self.assertFalse((root/'30_runs').exists())
 def test_reused_full_result_retains_same_gates(self):
  self.save(status='REUSED');self.db.execute("UPDATE simulation_handoffs SET state='REUSED'");self.db.commit()
  self.assertEqual(set(self.feed()),{'good'})
 def test_wrong_size_fail_closed(self):
  self.save();self.db.execute('UPDATE evidence SET size=size+1');self.db.commit();self.assertEqual(self.feed(),{})
 def test_prepared_handoff_never_admitted(self):
  self.save();self.db.execute("UPDATE simulation_handoffs SET state='RUNNING'");self.db.commit();self.assertEqual(self.feed(),{})
 def test_non_required_failure_also_blocks(self):
  self.save(checks=self.result['checks']+[{'name':'LOW_2Y_SHARPE','result':'FAIL'}]);self.assertEqual(self.feed(),{})
 def test_required_pending_not_pass(self):
  checks=[dict(c) for c in self.result['checks']];checks[0]['result']='PENDING'
  self.save(checks=checks);self.assertEqual(self.feed(),{})
 def test_red_cache_excludes_original_alpha(self):
  self.save();p=self.root/'30_runs/delivery_watch';p.mkdir(parents=True)
  (p/'live_cache.json').write_text(encode({'good':{'at':1,'detail':{'color':'RED'}}}));self.assertEqual(self.feed(),{})
 def test_db_remains_unchanged_by_projection(self):
  self.save();before=self.db.total_changes;schema=self.db.execute('SELECT sql FROM sqlite_master ORDER BY name').fetchall()
  self.feed();self.assertEqual(self.db.total_changes,before)
  self.assertEqual(self.db.execute('SELECT sql FROM sqlite_master ORDER BY name').fetchall(),schema)
 def test_nonfinite_metrics_fail_closed(self):
  self.save(sharpe='3.41');self.assertEqual(self.feed(),{})
