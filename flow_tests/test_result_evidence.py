import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import smart_machine as M
class ResultEvidenceTests(unittest.TestCase):
 def test_full_result_retains_actual_checks_for_learning_without_extra_requests(self):
  m=object.__new__(M.SmartMachine);m.clock=lambda:1000;rows=[];m._record=lambda j,status,**kw:rows.append(kw)
  detail=dict(sharpe=2,fitness=.9,turnover=.2,margin_bp=4,long=100,short=100,mode='FULL',checks={'LOW_FITNESS':['FAIL',.9,1],'PROD_CORRELATION':['PENDING',None,.7]})
  m._record_ok({},'alpha',detail,'sim')
  self.assertEqual(rows[0]['fails'],['LOW_FITNESS']);self.assertEqual(rows[0]['checks'][1]['result'],'PENDING')
 def test_missing_checks_are_unknown_not_empty_pass_set(self):
  m=object.__new__(M.SmartMachine);m.clock=lambda:1000;rows=[];m._record=lambda j,status,**kw:rows.append(kw)
  detail=dict(sharpe=2,fitness=.9,turnover=.2,margin_bp=4,long=100,short=100,mode='FULL')
  m._record_ok({},'alpha',detail,'sim');self.assertIsNone(rows[0]['fails'])
if __name__=='__main__':unittest.main()
