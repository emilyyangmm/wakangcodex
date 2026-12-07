import tempfile,unittest
from pathlib import Path
from research_flow.store import Store
from research_flow.user_marks import UserMarks
class UserMarksTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp(prefix='brain-marks-'));self.s=Store(self.root/'flow.sqlite',self.root);self.addCleanup(self.s.con.close);self.m=UserMarks(self.s)
 def test_blue_and_purple_focus_without_invented_pc(self):
  self.m.observe({'id':'a','color':'BLUE'},100);self.m.observe({'id':'p','color':'PURPLE'},100)
  self.assertEqual(self.m.lookup('a',100)['focus'],'METRICS')
  self.assertEqual(self.m.lookup('p',100)['turnover_target'],[.15,.30])
  self.m.observe({'id':'r','color':'RED'},100);r=self.m.lookup('r',100)
  self.assertTrue(r['excluded']);self.assertNotIn('pc',r)
 def test_live_clear_replaces_color_and_stale_blue_is_not_priority(self):
  self.m.observe({'id':'a','color':'BLUE'},100);self.m.observe({'id':'a','color':None},101)
  self.assertIsNone(self.m.lookup('a',101)['color'])
  self.m.observe({'id':'b','color':'BLUE'},100);self.assertFalse(self.m.lookup('b',100000)['priority'])
 def test_filtered_scan_rejects_unfiltered_response(self):
  class Platform:
   def get(self,*a,**kw):return {'count':1,'results':[{'id':'r','color':'RED'}]}
  self.assertEqual(self.m.refresh(Platform(),100)['status'],'WAIT_MARKS')
  self.assertFalse(self.m.lookup('r',100))

 def test_supported_live_full_mark_becomes_hash_bound_research_seed(self):
  import sqlite3
  from research_flow.sources import read_source,classify
  foundation=self.root/'foundation';foundation.mkdir()
  db=sqlite3.connect(foundation/'field_meta.sqlite');db.execute('CREATE TABLE field_meta(field,region,dataset,type,description)');db.execute("INSERT INTO field_meta VALUES('f','USA','ds','MATRIX','daily score')");db.commit();db.close()
  detail={'id':'a','color':'PURPLE','status':'UNSUBMITTED','regular':{'code':'rank(f)'},'settings':{'simulationMode':'FULL','region':'USA','universe':'TOP3000','delay':1},'is':{'sharpe':2.1,'fitness':1.4,'turnover':.35,'checks':[]}}
  self.m.observe(detail,100);self.assertEqual(self.m.ingest()['queued'],1)
  tid=self.m.data['items']['a']['research_task'];task=self.s.task(tid);raw,error=read_source(self.s,task)
  self.assertIsNone(error);self.assertEqual(raw['base']['expr'],'rank(f)');self.assertTrue(classify(raw)['user_quality']['has_signal'])
  self.s.check_evidence([task['payload']['source_evidence']])

 def test_user_rejection_overrides_blue_without_inventing_pc(self):
  from research_flow.store import encode
  self.m.observe({'id':'a','color':'BLUE'},100)
  (self.m.path.parent/'rejections.json').write_text(encode({'items':{'a':{'reason':'用户确认不采用','pc':None}}}))
  mark=self.m.lookup('a',101);self.assertTrue(mark['excluded']);self.assertFalse(mark['priority'])
  self.assertEqual(self.m.ingest()['queued'],0)
  self.assertEqual(self.m.data['items']['a']['research_admission'],'USER_REJECTED_ORIGINAL')

 def test_restoring_one_blue_preserves_other_rejections(self):
  from research_flow.store import encode
  path=self.m.path.parent/'rejections.json'
  self.m.observe({'id':'blue','color':'BLUE'},100)
  path.write_text(encode({'items':{'other':{'reason':'PC高'}}}))
  self.assertTrue(self.m.lookup('blue',101)['priority'])
  self.assertFalse(self.m.lookup('blue',101)['excluded'])
  self.assertTrue(self.m.lookup('other',101)['excluded'])
