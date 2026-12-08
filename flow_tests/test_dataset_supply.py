import json,sqlite3,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from tools.dataset_supply import DatasetSupply
from tools.dataset_supply import selection_key

class DatasetSupplyTests(unittest.TestCase):
 def test_user_selection_order_sweet_then_new_then_blue_then_arc(self):
  base=dict(field='x',alphas=5,coverage=.95,created='2026-06-01',users=5,arc_partner_regions=[])
  self.assertLess(selection_key(dict(base,alphas=8)),selection_key(dict(base,alphas=0,created='2026-12-01',users=0)))
  self.assertLess(selection_key(dict(base,created='2026-11-01',users=10)),selection_key(dict(base,users=0)))
  self.assertLess(selection_key(dict(base,users=1)),selection_key(dict(base,users=8,arc_partner_regions=['USA'])))
  self.assertLess(selection_key(dict(base,arc_partner_regions=['USA'])),selection_key(base))
 def setUp(self):
  self.root=Path(tempfile.mkdtemp());f=self.root/'foundation';f.mkdir();c=sqlite3.connect(f/'fields.sqlite');c.execute('create table fields(ds,cat,region,type)');c.executemany('insert into fields values(?,?,?,?)',[('a','fundamental','HKG','MATRIX'),('b','risk','HKG','VECTOR'),('news79','news','HKG','MATRIX'),('model110','model','HKG','MATRIX')]);c.commit();c.close();self.calls=[]
  def get(url,params,**kw):
   ds=params['dataset.id'];self.calls.append(ds)
   return SimpleNamespace(status_code=200,headers={},json=lambda:{'results':[{'id':ds+'_score'+str(i),'dataset':{'id':ds},'region':'HKG','universe':'TOP800','delay':1,'type':'MATRIX','alphaCount':3,'coverage':.95} for i in range(4)]})
  self.client=SimpleNamespace(get=get);self.settings=dict(region='HKG',universe='TOP800',delay=1,instrumentType='EQUITY');self.plan={'coverage_campaign':{'enabled':True},'fields':[]};self.now=1000
 def test_prepare_only_two_per_dataset_and_rotate_after_ack(self):
  s=DatasetSupply(self.root,self.client,lambda:self.now);a=s.tick(self.plan,{},self.settings)
  self.assertEqual(len(a['fields']),2);s.ack(a['dataset']);self.now+=91;b=s.tick(self.plan,{},self.settings)
  self.assertNotEqual(a['dataset'],b['dataset']);self.assertNotIn('news79',self.calls);self.assertNotIn('model110',self.calls)
 def test_unacked_delivery_survives_restart_without_duplicate_get(self):
  a=DatasetSupply(self.root,self.client,lambda:self.now).tick(self.plan,{},self.settings);self.now+=91
  b=DatasetSupply(self.root,self.client,lambda:self.now).tick(self.plan,{},self.settings)
  self.assertEqual(a['fields'],b['fields']);self.assertEqual(len(self.calls),1)
 def test_disabled_does_not_query(self):
  self.plan['coverage_campaign']['enabled']=False
  self.assertEqual(DatasetSupply(self.root,self.client,lambda:self.now).tick(self.plan,{},self.settings)['status'],'DISABLED');self.assertFalse(self.calls)
 def test_live_rows_are_accepted_by_existing_worker_priority_queue(self):
  import sys
  sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
  import smart_machine as M
  supply=DatasetSupply(self.root,self.client,lambda:self.now);result=supply.tick(self.plan,{},self.settings)
  m=object.__new__(M.SmartMachine);m.plan=self.plan;m.ai={'opened_idx':[],'priority':[]};m.state={'cursor':0,'closed':{},'families':{}};m.run_dir=self.root/'run';m.run_dir.mkdir();m._event=lambda *a,**k:None
  self.assertIsNone(m._add_fields({'fields':result['fields'],'source':'hkg_dataset_coverage','front':True}))
  self.assertEqual(m.ai['priority'],[0,1]);self.assertEqual(len(m.plan['fields']),2)

 def test_theme_activation_rechecks_previously_prepared_datasets(self):
  from tools.theme_catalog import save_catalog
  self.now=1796649000
  save_catalog(self.root,self.settings,{'at':self.now,'theme':{'id':'T','startDate':'2026-12-01','endDate':'2027-01-03'},'fields':{},'scope':self.settings})
  self.plan.update(theme_required=True,fields=[{'dataset':'a','field':'old_a'},{'dataset':'b','field':'old_b'}])
  def get(url,params,**kw):
   ds=params['dataset.id'];self.calls.append(ds)
   return SimpleNamespace(status_code=200,headers={},json=lambda:{'results':[{'id':ds+'_new','dataset':{'id':ds},'region':'HKG','universe':'TOP800','delay':1,'type':'MATRIX','alphaCount':3,'coverage':.95,'themes':[{'id':'T'}]}]})
  self.client.get=get
  supply=DatasetSupply(self.root,self.client,lambda:self.now)
  supply.data['datasets']={d:{'status':'LIVE_PREPARED','at':self.now-100,'next_at':self.now+21600} for d in ('a','b')}
  result=supply.tick(self.plan,{},self.settings)
  self.assertEqual(result['status'],'READY');self.assertTrue(self.calls)
  self.assertTrue(result['fields'][0]['field'].endswith('_new'))

 def test_identifiers_are_not_numeric_seed_fields(self):
  from tools.dataset_supply import primary_signal_field
  self.assertFalse(primary_signal_field('mdl50_bk_adr_ticker'))
  self.assertFalse(primary_signal_field('insd5_nm_kor'))
  self.assertFalse(primary_signal_field('financial_reporting_currency_code_3'))
  self.assertTrue(primary_signal_field('business_model_clarity_score_4'))
  self.assertTrue(primary_signal_field('creditworthiness_letter_rating_numeric_main'))

 def test_campaign_only_discovers_requested_categories(self):
  self.plan['allowed_categories']=['fundamental','analyst','pv']
  supply=DatasetSupply(self.root,self.client,lambda:self.now);a=supply.tick(self.plan,{},self.settings);supply.ack(a['dataset']);self.now+=91
  b=supply.tick(self.plan,{},self.settings)
  self.assertEqual(a['dataset'],'a');self.assertEqual(b['status'],'WAIT_UNCOVERED_DATASET');self.assertNotIn('b',self.calls)
 def test_new_campaign_keeps_old_supply_file_separate(self):
  old=DatasetSupply(self.root,self.client,lambda:self.now);old.data={'datasets':{'a':{'status':'LIVE_PREPARED'}},'marker':'old'};old.save()
  self.plan['coverage_campaign']['id']='hkg_group4'
  old.tick(self.plan,{},self.settings)
  original=json.loads((self.root/'30_runs/dataset_supply/hkg_top800_d1.json').read_text())
  self.assertEqual(original['marker'],'old');self.assertNotEqual(old.path.name,'hkg_top800_d1.json')
 def test_breadth_revisits_prepared_dataset_and_skips_already_planned_fields(self):
  self.plan['allowed_categories']=['fundamental'];self.plan['breadth_mode']=True
  supply=DatasetSupply(self.root,self.client,lambda:self.now);a=supply.tick(self.plan,{},self.settings);supply.ack(a['dataset'])
  self.plan['fields']=a['fields'];self.now+=91
  b=supply.tick(self.plan,{},self.settings)
  self.assertEqual(b['status'],'READY');self.assertEqual(b['dataset'],'a')
  self.assertFalse({f['field'] for f in a['fields']} & {f['field'] for f in b['fields']})
 def test_breadth_empty_first_page_moves_to_next_page(self):
  self.plan.update(breadth_mode=True,allowed_categories=['fundamental'])
  self.plan['fields']=[{'field':'a_score'+str(i),'dataset':'a'} for i in range(4)]
  calls=[]
  def get(url,params,**kw):
   calls.append(params['offset']);offset=params['offset']
   return SimpleNamespace(status_code=200,headers={},json=lambda:{'count':100,'results':[{'id':'a_score'+str(i+offset),'dataset':{'id':'a'},'region':'HKG','universe':'TOP800','delay':1,'type':'MATRIX','alphaCount':3,'coverage':.95} for i in range(4)]})
  self.client.get=get;supply=DatasetSupply(self.root,self.client,lambda:self.now)
  supply.tick(self.plan,{},self.settings);self.now+=91;supply.tick(self.plan,{},self.settings)
  self.assertIn(50,calls)
