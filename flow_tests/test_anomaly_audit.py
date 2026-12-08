import datetime,json,tempfile,unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from tools import smart_policy as P
from tools.signal_strength import assess

class AnomalyTests(unittest.TestCase):
 def row(self,**changes):
  r=dict(expr='rank(score)',alpha='a',status='OK',mode='FULL',settings={'simulationMode':'FULL'},sharpe=3.24,fitness=5.02,long=400,short=350)
  r.update(changes);return r
 def test_high_score_is_review_not_field_blacklist(self):
  row=self.row();self.assertIsNone(P.artifact(row))
  family={'stage':'FIRST','field':'score'}
  d=P.decide(family,[row],{})
  self.assertEqual(d['verdict'],'ANOMALY_REVIEW');self.assertNotIn('blacklist',d)
  self.assertFalse(assess(row)['has_signal'])
 def test_bad_sibling_does_not_kill_valid_seed(self):
  family={'stage':'FIRST','field':'score'}
  d=P.decide(family,[self.row(),self.row(alpha='good',sharpe=1.5,fitness=1.1)],{})
  self.assertEqual(d.get('next'),'CONFIRM');self.assertNotIn('blacklist',d)
 def test_user_confirmed_inactive_tail_is_never_research_seed(self):
  r=self.row(fitness=2.2,anomaly_audit={'state':'ANOMALY','reason':'用户确认后段全0'})
  self.assertFalse(assess(r)['has_signal']);self.assertIn('后段全0',P.artifact(r))
 def test_zero_2y_without_activity_proof_is_review_not_confirmed(self):
  from tools.anomaly_audit import classify
  r=self.row(fitness=2.2,checks=[{'name':'LOW_2Y_SHARPE','result':'WARNING','value':0}])
  self.assertEqual(classify(r)['state'],'REVIEW');self.assertFalse(assess(r)['has_signal'])
 def test_real_high_score_with_verified_active_tail_is_kept(self):
  r=self.row(anomaly_audit={'state':'ACTIVE','reason':'完整PnL尾段有效'})
  self.assertTrue(assess(r)['has_signal']);self.assertIsNone(P.anomaly(r))
 def series(self,flat=False):
  start=datetime.date(2022,1,1)
  return {(start+datetime.timedelta(days=i)).isoformat():float(min(i,119) if flat else i+(i%3)) for i in range(220)}
 def test_flat_pnl_tail_confirmed_and_active_pnl_not_flagged(self):
  from tools.anomaly_audit import inspect_pnl
  self.assertEqual(inspect_pnl(self.series(True),'2022-08-08')['state'],'ANOMALY')
  self.assertEqual(inspect_pnl(self.series(False),'2022-08-08')['state'],'ACTIVE')
 def test_missing_or_truncated_pnl_never_passes(self):
  from tools.anomaly_audit import inspect_pnl
  for series in ({},dict(list(self.series().items())[:100])):
   self.assertEqual(inspect_pnl(series,'2022-08-08')['state'],'REVIEW')
 def test_cache_proof_is_bound_to_exact_jobkey(self):
  from tools.anomaly_audit import evidence
  root=Path(tempfile.mkdtemp());p=root/'30_runs/anomaly_audit/latest.json';p.parent.mkdir(parents=True)
  p.write_text(json.dumps({'items':{'a':{'jobkey':'one','state':'ANOMALY','reason':'confirmed'}}}))
  self.assertEqual(evidence(root,{'alpha':'a','jobkey':'one'})['state'],'ANOMALY')
  self.assertIsNone(evidence(root,{'alpha':'a','jobkey':'two'}))

 def test_final_gate_never_ignores_confirmed_anomaly(self):
  verdict=P.final_verdict(self.row(fitness=2.2,anomaly_audit={'state':'ANOMALY','reason':'后段全0'}),.2,.2,[[2022,1.8],[2023,1.9]])
  self.assertIn('ANOMALY',verdict['fails'])
