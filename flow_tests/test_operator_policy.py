import unittest
from research_flow.operator_policy import inspect,contract
class OperatorPolicyTests(unittest.TestCase):
 def test_no_user_banned_operators(self):
  self.assertEqual(contract()['banned_operators'],[])
  for expr in ('trade_when(rank(f)>0.5,rank(f),-1)','add(f,g)','multiply(f,g)'):
   self.assertTrue(inspect(expr,8)['passed'])
 def test_keeps_structural_and_complexity_checks(self):
  self.assertFalse(inspect('rank(f',8)['passed'])
  self.assertFalse(inspect('rank('*9+'f'+')'*9,8)['passed'])
  self.assertFalse(inspect('f',8)['passed'])
