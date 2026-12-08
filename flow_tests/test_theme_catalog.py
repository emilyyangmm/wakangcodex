import tempfile,unittest
from pathlib import Path
from tools.theme_catalog import record_fields,allows,save_catalog

class ThemeCatalogTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp());self.now=1796640000;self.st={'region':'HKG','universe':'TOP800','delay':1,'instrumentType':'EQUITY'}
  self.theme={'id':'hkg','name':'HKG/D1','startDate':'2026-12-07','endDate':'2027-01-03','multiplier':2}
  save_catalog(self.root,self.st,{'at':self.now,'theme':self.theme,'fields':{}})
 def row(self):return dict(id='foo',dataset={'id':'ds'},region='HKG',universe='TOP800',delay=1,type='MATRIX',themes=[{'id':'hkg'}])
 def test_exact_theme_scope_and_freshness_required(self):
  record_fields(self.root,self.st,[self.row()],self.now,theme_requested=True)
  self.assertTrue(allows(self.root,self.st,['foo'],self.now));self.assertFalse(allows(self.root,self.st,['unknown'],self.now))
  self.assertFalse(allows(self.root,dict(self.st,universe='TOP500'),['foo'],self.now));self.assertFalse(allows(self.root,self.st,['foo'],self.now+22000))
 def test_recommended_dataset_is_not_field_proof(self):
  row=self.row();row['themes']=[];record_fields(self.root,self.st,[row],self.now,theme_requested=True)
  self.assertFalse(allows(self.root,self.st,['foo'],self.now))
 def test_unfiltered_or_wrong_region_response_is_not_proof(self):
  record_fields(self.root,self.st,[self.row()],self.now,theme_requested=False)
  self.assertFalse(allows(self.root,self.st,['foo'],self.now))
  row=self.row();row['region']='USA';record_fields(self.root,self.st,[row],self.now,theme_requested=True)
  self.assertFalse(allows(self.root,self.st,['foo'],self.now))
 def test_worker_does_not_batch_unverified_pending_fields(self):
  import sys
  sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
  import smart_machine as M
  record_fields(self.root,self.st,[self.row()],self.now,theme_requested=True)
  m=object.__new__(M.SmartMachine);m.root=self.root;m.settings=self.st;m.clock=lambda:self.now;m.plan={'theme_required':True};m.results={}
  m.state={'pending':['unknown','known'],'solo':[]}
  m._quota_left=lambda:100
  m.jobs={k:{'job':k,'stage':'FIRST','free':True,'settings':self.st,'case':{'fields':[f]}} for k,f in [('unknown','bar'),('known','foo')]}
  self.assertEqual(m._postable(),1)
  picked=m._take_group(6,100)
  self.assertEqual([x['job'] for x in picked],['known']);self.assertEqual(m.state['pending'],['unknown'])

class PendingPriorityTests(unittest.TestCase):
 def test_paid_discovery_precedes_free_supplement_at_same_stage(self):
  import sys
  sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
  import smart_machine as M
  m=object.__new__(M.SmartMachine);m.plan={'theme_required':False};m.state={'pending':['free','paid']}
  m.jobs={n:{'free':n=='free','stage':'FIRST'} for n in ('free','paid')}
  self.assertEqual(m._next_pending(True),'paid')
  self.assertEqual(m._next_pending(False),'free')

class ThemeVerifierColdStartTests(unittest.TestCase):
 def test_theme_preflight_initializes_client_before_refresh(self):
  from research_flow.bridge import PlatformVerifier
  from unittest.mock import patch
  from types import SimpleNamespace
  import tempfile
  root=Path(tempfile.mkdtemp());v=PlatformVerifier(root)
  client=object()
  def initialize():v.client=client
  def refresh(root,actual,settings,now):self.assertIs(actual,client)
  with patch.object(v,'_ensure_client',initialize,create=True), patch('tools.theme_catalog.refresh',refresh),patch('tools.theme_catalog.allows',return_value=True):
   self.assertTrue(v.theme_field('f',{'region':'HKG','universe':'TOP800','delay':1}))
