import json,tempfile,unittest
from pathlib import Path
from research_flow.store import Store
from research_flow.regional_experience import retrieve

class RegionalExperienceTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp());self.s=Store(self.root/'flow.sqlite',self.root);self.addCleanup(self.s.con.close)
  (self.root/'30_runs').mkdir()
 def write(self,rows,submitted=[]):
  (self.root/'30_runs/platform_alphas.jsonl').write_text('\n'.join(json.dumps(x) for x in rows))
  (self.root/'30_runs/submitted_alphas.json').write_text(json.dumps(submitted))
 def row(self,aid,**kw):return dict(id=aid,region='HKG',universe='TOP800',delay=1,mode='FULL',code='rank(foo)',sharpe=2.,fitness=1.2,turnover=.2,neut='MARKET',**kw)
 def test_old_hkg_history_and_submitted_are_available_without_retesting(self):
  self.write([self.row('hk')],[{'id':'old','region':'HKG','universe':'TOP500','code':'rank(foo)','sharpe':1.4,'fitness':.8}])
  x=retrieve(self.s,'foo',{'region':'HKG','delay':1,'universe':'TOP800'})
  self.assertEqual(x['counts']['full'],1);self.assertEqual(x['counts']['historical_submitted'],1)
  self.assertEqual({e['alpha'] for e in x['examples']},{'hk','old'})
  self.assertTrue(all(e.get('evidence') for e in x['examples']))
  self.assertEqual(next(e for e in x['examples'] if e['alpha']=='old')['settings'].get('delay'),None)
 def test_region_and_known_delay_mismatch_excluded(self):
  a=self.row('usa');a['region']='USA';b=self.row('d0');b['delay']=0
  self.write([a,b,self.row('hk')]);x=retrieve(self.s,'foo',{'region':'HKG','delay':1})
  self.assertEqual([e['alpha'] for e in x['examples']],['hk'])
 def test_exact_field_beats_unrelated_high_fitness_and_red_is_lesson_only(self):
  a=self.row('unrelated');a.update(code='rank(foobar)',fitness=4)
  self.write([a,self.row('red',color='RED')]);x=retrieve(self.s,'foo',{'region':'HKG','delay':1})
  self.assertEqual(x['examples'][0]['alpha'],'red');self.assertTrue(x['examples'][0]['original_excluded'])
  self.assertFalse(x['current_submittability_established'])
 def test_unknown_mode_is_not_full_and_same_id_deduplicates(self):
  a=self.row('a');a.pop('mode');self.write([a],[{'id':'a','region':'HKG','code':'rank(foo)'}])
  x=retrieve(self.s,'foo',{'region':'HKG','delay':1});self.assertEqual(x['counts']['full'],0)
  self.assertEqual(x['counts']['unique'],1)
