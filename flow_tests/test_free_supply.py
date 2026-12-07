import json,sqlite3,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from free_pool_supply import FreeSupply
class SupplyTests(unittest.TestCase):
 def test_hkg_refresh_keeps_separate_scope_and_does_not_reuse_usa(self):
  c=sqlite3.connect(self.root/'foundation/fields.sqlite');c.execute("insert into fields values('hk','model10','HKG',0,.9,'MATRIX')");c.commit();c.close()
  old=self.path.read_bytes()
  client=self.client([{'id':'hk','dataset':{'id':'model10'},'type':'MATRIX','alphaCount':0,'coverage':.9}])
  out=FreeSupply(self.root,client,clock=lambda:self.now).tick({},dict(instrumentType='EQUITY',region='HKG',universe='TOP800',delay=1))
  self.assertEqual(out['added'],1);self.assertEqual(self.calls[0]['region'],'HKG')
  self.assertEqual(self.path.read_bytes(),old)
  d=json.loads((self.root/'foundation/free_fields_hkg_top800_d1.json').read_text());self.assertEqual(d['zero_fields'],['hk'])
 def setUp(self):
  self.root=Path(tempfile.mkdtemp(prefix='brain-free-supply-'));self.now=1796428800
  f=self.root/'foundation';f.mkdir();self.path=f/'free_fields_usa_top3000_d1.json'
  self.path.write_text(json.dumps({'valid_through':'2026-12-06','fields':[{'field':'old','dataset':'ds'}],'zero_fields':['old']}))
  c=sqlite3.connect(f/'fields.sqlite');c.execute('create table fields(field,ds,region,alphas,cov,type)');c.executemany('insert into fields values(?,?,?,?,?,?)',[('new','model10','USA',0,.9,'MATRIX'),('b','model110','USA',0,.9,'MATRIX')]);c.commit();c.close();self.calls=[]
 def client(self,rows,status=200):
  def get(url,params=None,**kw):
   self.calls.append(params);return SimpleNamespace(status_code=status,headers={'Retry-After':'120'},json=lambda:{'count':len(rows),'results':rows})
  return SimpleNamespace(get=get)
 def row(self,name='new',**kw):
  return dict(id=name,alphaCount=0,dataset={'id':'model10'},type='MATRIX',coverage=.9,**kw)
 def tick(self,c):return FreeSupply(self.root,c,lambda:self.now).tick({},dict(region='USA',universe='TOP3000',delay=1,instrumentType='EQUITY'))
 def test_append_preserves_prefix_and_allows_model_but_exact_zero_only(self):
  rows=[self.row(),dict(self.row('paid'),alphaCount=1),dict(self.row('unknown'),alphaCount=None),dict(self.row('wrong'),dataset={'id':'other'})]
  self.assertEqual(self.tick(self.client(rows))['added'],1)
  d=json.loads(self.path.read_text());self.assertEqual([x['field'] for x in d['fields']],['old','new']);self.assertIn('new',d['zero_fields'])
  self.assertEqual(self.calls[0]['dataset.id'],'model10')
 def test_restart_backoff_and_dedup(self):
  c=self.client([self.row()]);self.tick(c);self.tick(c);self.assertEqual(len(self.calls),1)
  self.now+=61;self.tick(c);self.assertEqual(len(json.loads(self.path.read_text())['fields']),2)
 def test_expired_snapshot_refreshes_only_live_verified_free_fields(self):
  self.now+=3*86400;r=self.tick(self.client([self.row()]));self.assertEqual(r['added'],1)
  value=json.loads(self.path.read_text());self.assertIn('new',value['zero_fields']);self.assertNotIn('old',value['zero_fields']);self.assertEqual(len(self.calls),1)
 def test_expired_snapshot_never_renews_on_http_failure(self):
  self.now+=3*86400;before=self.path.read_bytes();self.tick(self.client([],429));self.assertEqual(self.path.read_bytes(),before)

 def test_429_preserves_queue_and_respects_retry(self):
  before=self.path.read_bytes();self.tick(self.client([],429));self.now+=61;self.tick(self.client([]));self.assertEqual(len(self.calls),1);self.assertEqual(before,self.path.read_bytes())
 def test_excluded_fields_and_processed_history_not_added(self):
  c=self.client([self.row()]);s=FreeSupply(self.root,c,lambda:self.now)
  s.tick({'closed':{'x':{'field':'new'}},'ai':{}},dict(region='USA',universe='TOP3000',delay=1,instrumentType='EQUITY'))
  self.assertEqual(len(json.loads(self.path.read_text())['fields']),1)
if __name__=='__main__':unittest.main()

class WorkerSupplyTests(unittest.TestCase):
 def test_exhausted_main_pool_reloads_after_bounded_supply(self):
  import smart_machine as M
  from unittest.mock import patch
  m=object.__new__(M.SmartMachine);m.plan={};m.state={'free_cursor':2};m.free_queue=[1,2];m.settings=dict(region='USA',universe='TOP3000',delay=1,instrumentType='EQUITY');m.root=Path('/tmp');m.client=object();m.clock=lambda:1000;m._event=lambda *a,**kw:None
  loaded=[];m._load_free_list=lambda:loaded.append(True)
  with patch('free_pool_supply.FreeSupply') as cls:
   cls.return_value.tick.return_value={'status':'APPENDED','added':3}
   m._refill_free();self.assertEqual(len(loaded),1)
 def test_injection_plan_never_receives_automatic_breadth(self):
  import smart_machine as M
  m=object.__new__(M.SmartMachine);m.plan={'injection_only':True}
  m._refill_free()

 def test_supply_network_failure_does_not_block_worker(self):
  import smart_machine as M
  from unittest.mock import patch
  m=object.__new__(M.SmartMachine);m.plan={};m.state={'free_cursor':2};m.free_queue=[1,2];m.settings={};m.root=Path('/tmp');m.client=object();m.clock=lambda:1000;m._event=lambda *a,**kw:None
  with patch('free_pool_supply.FreeSupply') as cls:
   cls.return_value.tick.side_effect=OSError('offline')
   m._refill_free()
   self.assertEqual(m.state['free_supply']['status'],'SUPPLY_ERROR')
