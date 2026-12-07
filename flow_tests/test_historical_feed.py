import json,tempfile,unittest
from pathlib import Path
from research_flow.store import Store
from research_flow.historical_feed import replenish

class HistoricalFeedTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp());self.s=Store(self.root/'flow.sqlite',self.root);self.addCleanup(self.s.con.close)
  (self.root/'30_runs').mkdir();self.settings=dict(region='HKG',universe='TOP800',delay=1,instrumentType='EQUITY',simulationMode='FULL',decay=4,neutralization='MARKET',truncation=.08,maxTrade='ON',language='FASTEXPR')
  row=dict(id='old',region='HKG',universe='TOP800',delay=1,mode='FULL',code='rank(foo)',sharpe=1.4,fitness=1.3,longCount=300,shortCount=300)
  (self.root/'30_runs/platform_alphas.jsonl').write_text(json.dumps(row))
  owner=self
  class Platform:
   def detail(self,aid):return dict(id=aid,color=None,status='UNSUBMITTED',settings=owner.settings,regular={'code':'rank(foo)'},**{'is':{'sharpe':1.4,'fitness':1.3,'turnover':.2,'longCount':300,'shortCount':300,'checks':[]}})
   def field(self,name,settings):return dict(id=name,dataset={'id':'ds'},type='MATRIX',alphaCount=1)
  self.platform=Platform()
 def test_old_valid_signal_is_live_verified_and_queued_once(self):
  x=replenish(self.s,self.platform,'HKG','opt',1000);self.assertEqual(x['state'],'QUEUED')
  t=self.s.task(x['task']);self.assertEqual(t['payload']['settings'],self.settings)
  self.assertTrue(t['payload']['historical_source']);self.assertEqual(replenish(self.s,self.platform,'HKG','opt',1400)['state'],'NO_UNTRIED_SOURCE')
 def test_live_red_never_queued(self):
  old=self.platform.detail;self.platform.detail=lambda aid:dict(old(aid),color='RED')
  self.assertEqual(replenish(self.s,self.platform,'HKG','opt',1000)['state'],'SOURCE_REJECTED');self.assertEqual(len(self.s.tasks()),0)
 def test_missing_live_settings_never_invented(self):
  old=self.platform.detail;self.platform.detail=lambda aid:dict(old(aid),settings={'region':'HKG'})
  self.assertEqual(replenish(self.s,self.platform,'HKG','opt',1000)['state'],'WAIT_VERIFIED_SOURCE');self.assertEqual(len(self.s.tasks()),0)
 def test_sparse_holdings_do_not_become_seed(self):
  p=self.root/'30_runs/platform_alphas.jsonl';d=json.loads(p.read_text());d['longCount']=1;p.write_text(json.dumps(d))
  self.assertEqual(replenish(self.s,self.platform,'HKG','opt',1000)['state'],'NO_UNTRIED_SOURCE')
