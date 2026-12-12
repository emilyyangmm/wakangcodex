import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from research_flow.store import Store
from research_flow.evolution import Evolution
class EvolutionTests(unittest.TestCase):
 def setUp(self):
  self.root=Path(tempfile.mkdtemp(prefix='brain-evolution-'));self.s=Store(self.root/'flow.sqlite',self.root);self.addCleanup(self.s.con.close);self.e=Evolution(self.s)
 def learning(self):return dict(coverage=[],effectiveness=[],process_rejections=0,ignored_sources=0,as_of=1)
 def test_daily_refresh_is_cached_and_hash_bound_across_restart(self):
  with patch.object(self.e.memory,'refresh',return_value={'status':'OK','facts':0}) as m,patch.object(self.e.learning,'refresh',return_value=self.learning()) as l:
   self.e.refresh(now=1796428800);self.e.refresh(now=1796428860);self.assertEqual(m.call_count,1);self.assertEqual(l.call_count,1)
  fresh=Evolution(self.s);self.assertEqual(fresh.refresh(now=1796428890)['status'],'READY')
  eid=self.s.con.execute("select value from config where key='evolution_latest'").fetchone()[0];path=self.s.con.execute('select path from evidence where id=?',(eid,)).fetchone()[0];Path(path).write_text('{}')
  self.assertEqual(Evolution(self.s).refresh(now=1796428900)['status'],'WAIT_LOCAL_EVIDENCE')
 def test_new_history_result_refreshes_same_day(self):
  self.s.con.execute('CREATE TABLE history_results(body TEXT)')
  with patch.object(self.e.memory,'refresh',return_value={'status':'OK','facts':0}) as m,patch.object(self.e.learning,'refresh',return_value=self.learning()):
   self.e.refresh(now=1796428800)
   with self.s.con:self.s.con.execute("INSERT INTO history_results VALUES('{}')")
   self.e.refresh(now=1796428860)
   self.assertEqual(m.call_count,2)
 def test_readable_notebook_reports_zero_supported_honestly(self):
  with patch.object(self.e.memory,'refresh',return_value={'status':'OK','facts':0,'comparisons':0,'supported_local':0}),patch.object(self.e.learning,'refresh',return_value=self.learning()):
   self.e.refresh(now=1796428800)
  text=(self.e.out/'本系统知识沉淀.md').read_text()
  self.assertIn('重复验证的局部经验：0',text)
  self.assertIn('不自动变成禁令',text)
 def test_no_history_is_not_claimed_as_verified_memory(self):
  r=self.e.refresh(now=1796428800)
  self.assertEqual(r['status'],'PARTIAL');self.assertEqual(r['memory']['status'],'FAILED')
 def test_failed_memory_retries_after_short_backoff(self):
  with patch.object(self.e.memory,'refresh',side_effect=[{'status':'FAILED'},{'status':'OK','facts':1}]) as m,patch.object(self.e.learning,'refresh',return_value=self.learning()):
   self.assertEqual(self.e.refresh(now=1796428800)['status'],'PARTIAL')
   self.e.refresh(now=1796428860);self.assertEqual(m.call_count,1)
   self.assertEqual(self.e.refresh(now=1796429101)['status'],'READY');self.assertEqual(m.call_count,2)
 def test_legacy_text_baseline_does_not_abort_daily_backfill(self):
  import json
  settings=dict(region='USA',universe='TOP3000',delay=1,decay=6,neutralization='SUBINDUSTRY',truncation=.08,simulationMode='FULL')
  t=self.s.add_task('legacy','depth','USA/ds',dict(dataset='ds',settings=settings))
  proposal={'proposal':{'baseline':'历史文字说明','variants':[dict(expr='rank(f)',mechanism='机制待测',changed_axis='MECHANISM',falsification='未改善')]}}
  p=self.root/'research.json';p.write_text(json.dumps(proposal));eid=self.s.add_evidence(p)
  with self.s.con:self.s.con.execute('UPDATE tasks SET result=?,evidence=? WHERE id=?',(json.dumps(proposal),json.dumps([eid]),t))
  self.e._backfill()
  self.assertEqual(self.s.con.execute('select count(*) from learning_proposals').fetchone()[0],1)


 def test_frequent_history_changes_do_not_write_unbounded_full_snapshots(self):
  self.s.con.execute('CREATE TABLE history_results(body TEXT)')
  with patch.object(self.e.memory,'refresh',return_value={'status':'OK','facts':0}),patch.object(self.e.learning,'refresh',return_value=self.learning()):
   self.e.refresh(now=1796428800)
   for i in range(5):
    with self.s.con:self.s.con.execute("INSERT INTO history_results VALUES('{}')")
    self.e.refresh(now=1796428860+i*60)
   self.assertEqual(len(list(self.e.out.glob('*.json.gz'))),1)
   self.e.refresh(now=1796450401)
   self.assertEqual(len(list(self.e.out.glob('*.json.gz'))),2)
 def test_compressed_checkpoint_remains_hash_verified_and_restartable(self):
  with patch.object(self.e.memory,'refresh',return_value={'status':'OK','facts':0}),patch.object(self.e.learning,'refresh',return_value=self.learning()):self.e.refresh(now=1796428800)
  eid=self.s.con.execute("select value from config where key='evolution_latest'").fetchone()[0]
  path=Path(self.s.con.execute('select path from evidence where id=?',(eid,)).fetchone()[0]);self.assertTrue(path.name.endswith('.json.gz'))
  self.assertEqual(Evolution(self.s).refresh(now=1796428890)['status'],'READY')
