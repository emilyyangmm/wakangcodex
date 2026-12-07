import unittest
from tools.delivery_quality import evaluate
class DeliveryTierTests(unittest.TestCase):
 def test_ra_minimum_and_double_two_are_distinct(self):
  for sh,fit,eligible,preferred in [(1.58,1,True,False),(2,2,True,True),(1.579,2,False,False),(2,.999,False,False),(3,.6,False,False)]:
   q=evaluate({'sharpe':sh,'fitness':fit});self.assertEqual(q['meets'],eligible);self.assertEqual(q['preferred'],preferred)
