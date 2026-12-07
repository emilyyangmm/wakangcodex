import unittest
from tools.signal_strength import assess,rank,continuation,handoff_decision
class SignalTests(unittest.TestCase):
 def row(self,sh=1.8,fit=1.1):return dict(alpha='a',status='OK',mode='FULL',sharpe=sh,fitness=fit,turnover=.2,long=1000,short=1000)
 def test_strong_seed_below_delivery_is_kept_for_amplification(self):
  r=assess(self.row());self.assertTrue(r['has_signal']);self.assertTrue(r['needs_amplification']);self.assertEqual(set(r['user_gaps']),{'USER_SHARPE_2','USER_FITNESS_2'})
 def test_target_follows_bottleneck_not_only_fitness(self):self.assertGreater(rank(self.row(2.1,1.9)),rank(self.row(1.2,2.3)))
 def test_worse_variants_do_not_replace_incumbent(self):
  base=self.row(1.9,1.8);variant=self.row(1.3,1.0);r=continuation(base,[variant],0);self.assertEqual(r['incumbent'],base);self.assertTrue(r['continue']);self.assertFalse(r['quality_progress'])
 def test_two_stagnant_rounds_change_hypothesis_not_kill_field(self):
  r=continuation(self.row(),[self.row(1.3,.9)],1,stagnant=1);self.assertTrue(r['continue']);self.assertTrue(r['switch_hypothesis'])
 def test_quality_reached_or_budget_bounded(self):
  self.assertFalse(continuation(self.row(2.2,2.1),[],0)['continue']);self.assertFalse(continuation(self.row(),[],5)['continue'])
 def test_unknown_quick_artifact_not_promoted(self):
  for change in [dict(mode='QUICK'),dict(sharpe=float('nan')),dict(long=1),dict(sharpe=7)]:
   x=self.row();x.update(change);self.assertFalse(assess(x)['has_signal'])
 def test_high_sharpe_thin_fitness_is_still_a_research_seed(self):
  r=assess(self.row(3,.6));self.assertTrue(r['has_signal']);self.assertTrue(r['needs_amplification']);self.assertFalse(r['quality_reached'])
 def test_closed_seed_handoff_does_not_claim_delivery(self):
  original={'verdict':'FINAL_FAIL','reason':'修复暂未完成'};out=handoff_decision(self.row(),original)
  self.assertTrue(out['handoff']);self.assertEqual(out['verdict'],'FINAL_FAIL');self.assertNotIn('handoff',original)
if __name__=='__main__':unittest.main()
