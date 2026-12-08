import unittest,sys,tempfile,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import smart_machine as M
from tools.stage1 import make_cases
class HkgCampaignTests(unittest.TestCase):
 def test_hkg_first_pass_contains_both_industry_probes(self):
  rows=make_cases([('ds','f','MATRIX',2)],mode='hkg')
  self.assertTrue(any('group_rank(' in x['expr'] and ',industry)' in x['expr'] for x in rows))
  self.assertTrue(any('group_zscore(' in x['expr'] and ',industry)' in x['expr'] for x in rows))
  self.assertEqual(len(rows),8)
 def test_other_regions_keep_existing_six_shapes(self):
  self.assertEqual(len(make_cases([('ds','f','MATRIX',2)])),6)
 def test_paused_dataset_pending_is_not_postable(self):
  m=object.__new__(M.SmartMachine);m.plan={'theme_required':False};m.ai={'skip_datasets':{'model1':'campaign'}}
  self.assertFalse(m._theme_job_allowed({'case':{'dataset':'model1'}}))
 def test_legacy_family_keeps_its_recorded_settings(self):
  m=object.__new__(M.SmartMachine);m.settings={'decay':4};m.jobs={'old':{'settings':{'decay':15}}}
  self.assertEqual(m._family_settings({'jobs':['old']}),{'decay':15})
  self.assertEqual(m._family_settings({'base_settings':{'decay':8},'jobs':[]}),{'decay':8})

 def test_old_campaign_pending_waits_without_being_deleted(self):
  m=object.__new__(M.SmartMachine);m.plan={'theme_required':False,'campaign_id':'new'};m.ai={}
  m.state={'families':{'old':{},'new':{'campaign_id':'new'}}}
  self.assertFalse(m._theme_job_allowed({'family':'old','case':{}}))
  self.assertTrue(m._theme_job_allowed({'family':'new','case':{}}))
 def test_breadth_free_open_rotates_away_from_recent_dataset(self):
  m=object.__new__(M.SmartMachine);m.plan={'breadth_mode':True,'campaign_id':'c'}
  m.state={'families':{'one':{'field':'old','dataset':'a','campaign_id':'c'}},'closed':{},'free_opened':[],'free_cursor':0,'skipped':{}}
  m._active=lambda:[];m.free_queue=[{'field':'a1','dataset':'a'},{'field':'a2','dataset':'a'},{'field':'b1','dataset':'b'}];m.free_set={'a1','a2','b1'}
  m._skip_reason=lambda *a,**kw:None;opened=[]
  m._open_family=lambda f:(opened.append(f) or {})
  self.assertTrue(m._open_free());self.assertEqual(opened[0]['dataset'],'b')
  self.assertEqual({f['field'] for f in m.free_queue},{'a1','a2','b1'})
  self.assertEqual(m.state['free_cursor'],0)
  self.assertTrue(m._open_free());self.assertEqual(opened[-1]['field'],'a1')
