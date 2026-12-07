import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from research_flow.store import Store
from research_flow.knowledge import Knowledge, sync, build_packet


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='brain-knowledge-'))
        (self.root/'foundation').mkdir()
        c = sqlite3.connect(self.root/'foundation/field_meta.sqlite')
        c.execute('CREATE TABLE field_meta(field,description,type,category,subcategory,dataset,region,sec_cov,date_cov,users,alphas,pm,created)')
        c.executemany('INSERT INTO field_meta VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)', [
            ('eps','earnings estimate','MATRIX','fund','x','dsA','USA',.9,.8,1,2,0,'2026-01'),
            ('eps','earnings estimate','MATRIX','fund','x','dsA','ASI',.9,.8,1,2,0,'2026-01'),
            ('flow','capital flows','VECTOR','fund','x','dsB','USA',.9,.8,0,0,0,'2026-01')])
        c.commit(); c.close()
        (self.root/'总纲.md').write_text('# Rules\n| U1 | 人工提交 |\n| U2 | model110禁用 |\n')
        self.s = Store(self.root/'flow.sqlite',self.root)
        self.addCleanup(self.s.con.close)
        self.k = Knowledge(self.root)

    def test_parameterized_fields_with_region_and_dataset(self):
        rows = self.k.fields('earnings',region='USA',dataset='dsA')
        self.assertEqual([x['field'] for x in rows],['eps'])
        self.assertEqual(self.k.fields("' OR 1=1 --"),[])
        self.assertEqual(self.k.counts()['field_rows'],3)
        self.assertTrue(rows[0]['source'].endswith('field_meta.sqlite'))
        self.assertIsNone(rows[0]['delay'])

    def test_rules_preserve_source_lines_and_packet_refuses_overflow(self):
        rules = self.k.rules('U1')
        self.assertEqual(rules[0]['line'],2)
        self.assertIn('人工提交', rules[0]['text'])
        tid = self.s.add_task('x','depth','USA/dsA/eps',{'goal':'调查'})
        packet = build_packet(self.s,self.k,tid,max_tokens=8000)
        self.assertTrue(packet['rules'])
        self.assertIn('not_instructions',packet)
        with self.assertRaises(ValueError):
            build_packet(self.s,self.k,tid,max_tokens=1)

    def test_sync_idempotent_and_bad_tail_waits_for_complete_line(self):
        d = self.root/'30_runs/smart_test/ai/requests'
        d.mkdir(parents=True)
        (d/'dsA.json').write_text(json.dumps({'dataset':'dsA','fields':[{'field':'eps'}]}))
        handoff = d.parent.parent/'handoff_seeds.jsonl'
        handoff.write_text('{"family":"f1","dataset":"dsA","field":"eps","base":{"alpha":"abc"}}\n{"family":')
        sync(self.s,['test']); sync(self.s,['test'])
        self.assertEqual(len(self.s.tasks()),2)
        self.assertEqual(self.s.stats()['quarantine'],1)
        with handoff.open('a') as f:
            f.write('"f2","dataset":"dsB","field":"flow","base":{"alpha":"def"}}\n')
        sync(self.s,['test'])
        self.assertEqual(len(self.s.tasks()),3)
        self.assertEqual(self.s.stats()['quarantine'],0)

    def test_invalid_requests_do_not_crash_other_imports(self):
        d=self.root/'30_runs/smart_test/ai/requests'; d.mkdir(parents=True)
        (d/'bad.json').write_text('[]')
        (d/'ok.json').write_text('{"dataset":"dsB"}')
        sync(self.s,['test'])
        self.assertEqual(len(self.s.tasks()),1)
        self.assertEqual(self.s.stats()['quarantine'],1)

    def test_completed_history_not_counted_without_actual_results(self):
        d=self.root/'30_runs/wave_sm_test'; d.mkdir(parents=True)
        (d/'results.jsonl').write_text('{"job":"j1","error":"timeout"}\n')
        sync(self.s,['test'])
        self.assertNotIn('COMPLETED',self.s.stats()['coverage'])

    def test_symlinked_request_outside_project_is_not_imported(self):
        d=self.root/'30_runs/smart_test/ai/requests'; d.mkdir(parents=True)
        outside=Path(tempfile.mkdtemp(prefix='outside-flow-'))/'external.json'
        outside.write_text('{"dataset":"outside","secret":"do-not-read"}')
        (d/'outside.json').symlink_to(outside)
        sync(self.s,['test'])
        self.assertEqual(self.s.tasks(),[])
        self.assertEqual(self.s.stats()['quarantine'],1)

    def test_late_job_history_reconciles_unknown_result(self):
        d=self.root/'30_runs/wave_sm_test'; d.mkdir(parents=True)
        (d/'results.jsonl').write_text('{"job":"j1","jobkey":"key1","status":"OK","alpha":"a","sharpe":2,"fitness":1.5}\n')
        sync(self.s,['test'])
        self.assertEqual(self.s.stats()['coverage'],{'UNKNOWN':1})
        (d/'jobs.jsonl').write_text('{"job":"j1","jobkey":"key1","settings":{"region":"USA","universe":"TOP3000","delay":1,"decay":4,"neutralization":"INDUSTRY","truncation":0.08,"simulationMode":"FULL"},"case":{"expr":"rank(eps)"}}\n')
        sync(self.s,['test'])
        self.assertEqual(self.s.stats()['coverage'],{'COMPLETED':1})

    def test_missing_rules_blocks_context(self):
        root=Path(tempfile.mkdtemp(prefix='missing-rules-'))
        with Store(root/'flow.sqlite',root) as s:
            tid=s.add_task('x','depth','USA/A',{})
            with self.assertRaises(ValueError):build_packet(s,Knowledge(root),tid)

    def test_job_without_expression_and_full_settings_stays_unknown(self):
        d=self.root/'30_runs/wave_sm_test';d.mkdir(parents=True)
        (d/'jobs.jsonl').write_text('{"job":"j","jobkey":"k","settings":{}}\n')
        (d/'results.jsonl').write_text('{"job":"j","jobkey":"k","status":"OK","alpha":"a","sharpe":2,"fitness":2}\n')
        sync(self.s,['test'])
        self.assertEqual(self.s.stats()['coverage'],{'UNKNOWN':1})

    def test_agents_plain_rules_have_versioned_manifest(self):
        (self.root/'AGENTS.md').write_text('禁止批量删除文件\n不要改用户规则')
        tid=self.s.add_task('a','depth','USA/A',{})
        packet=build_packet(self.s,self.k,tid)
        paths=[x['path'] for x in packet['rule_sources']]
        self.assertIn(str((self.root/'AGENTS.md').resolve()),paths)
        agent=next(x for x in packet['rule_sources'] if x['path'].endswith('AGENTS.md'))
        self.assertTrue(agent['digest'])
        self.assertIn('禁止批量删除',agent['required_text'])

if __name__=='__main__':unittest.main()
