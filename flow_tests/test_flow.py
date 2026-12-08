import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from research_flow.store import Store
from research_flow.runner import tick, next_packet, write_report


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.mkdtemp(prefix='brain-runner-'))
        (self.root/'总纲.md').write_text('| U1 | 人工提交 |')
        self.s=Store(self.root/'30_runs/research_flow/flow.sqlite',self.root)
        self.addCleanup(self.s.con.close)

    def test_no_model_tick_never_claims_or_writes_live_directives(self):
        tid=self.s.add_task('x','depth','USA/A/eps',{'goal':'核对'})
        result=tick(self.s,[])
        self.assertEqual(result['model'],'BLOCKED_MODEL_CONFIG')
        self.assertEqual(self.s.task(tid)['state'],'QUEUED')
        self.assertFalse(list(self.root.glob('30_runs/smart_*/ai/directives.jsonl')))
        self.assertTrue((self.root/'30_runs/research_flow/latest.md').exists())

    def test_explicit_offline_packet_and_resume(self):
        self.s.add_task('a','depth','USA/A/eps',{})
        self.s.add_task('b','breadth','USA/B/eps',{})
        self.s.pause(True)
        self.assertIsNone(next_packet(self.s,'researcher'))
        self.s.pause(False)
        packet=next_packet(self.s,'researcher')
        self.assertEqual(packet['task']['key'],'a')
        self.assertEqual(self.s.stats()['states'],{'QUEUED':1,'RUNNING':1})
        with Store(self.root/'30_runs/research_flow/flow.sqlite',self.root) as reopened:
            self.assertEqual(reopened.task(packet['task']['id'])['owner'],'researcher')

    def test_overflow_does_not_leave_task_claimed(self):
        tid=self.s.add_task('huge','depth','USA/A',{'goal':'x'*30000})
        self.s.add_task('normal','breadth','USA/B',{})
        packet=next_packet(self.s,'researcher')
        self.assertEqual(packet['task']['key'],'normal')
        self.assertEqual(self.s.task(tid)['state'],'BLOCKED')

    def test_postclaim_packet_failure_is_blocked_with_actual_reason(self):
        from unittest.mock import patch
        tid=self.s.add_task('postclaim','depth','USA/A',{})
        def build(store,*args,**kwargs):
            if store.task(tid)['state']=='RUNNING':raise ValueError('context budget exceeded after claim')
            return {}
        with patch('research_flow.runner.build_packet',side_effect=build):
            with self.assertRaises(ValueError):next_packet(self.s,'researcher',task_id=tid)
        self.assertEqual(self.s.task(tid)['state'],'BLOCKED')
        row=self.s.con.execute("select body from events where task=? and kind='packet_failed'",(tid,)).fetchone()
        self.assertIn('after claim',row[0])

    def test_context_does_not_grow_when_claim_adds_private_runtime_fields(self):
        from research_flow.knowledge import Knowledge,build_packet
        tid=self.s.add_task('stable-packet','depth','USA/A',{'goal':'compare'})
        before=build_packet(self.s,Knowledge(self.root),tid)
        self.s.claim('research-owner',task_id=tid)
        after=build_packet(self.s,Knowledge(self.root),tid)
        self.assertEqual(before['task'],after['task'])
        self.assertNotIn('claim_token',after['task'])
        self.assertEqual(before['conservative_token_bound'],after['conservative_token_bound'])

    def test_model_packet_excludes_queue_routing_payload_duplicates(self):
        from research_flow.knowledge import Knowledge,build_packet
        tid=self.s.add_task('routing','depth','USA/A',{'goal':'保留真实任务目标','compiler_notes':'x'*20000})
        p=build_packet(self.s,Knowledge(self.root),tid)
        self.assertEqual(p['task']['payload']['goal'],'保留真实任务目标')
        self.assertNotIn('compiler_notes',p['task']['payload'])
        self.assertIn('compiler_notes',self.s.task(tid)['payload'])

    def test_daily_report_idempotent_and_clear_about_no_autonomy(self):
        write_report(self.s,day='2026-12-03');write_report(self.s,day='2026-12-03')
        files=list((self.root/'30_runs/research_flow/reports').glob('*.md'))
        self.assertEqual(len(files),1)
        self.assertIn('尚未接入真实模型',files[0].read_text())

    def test_cli_status_works_from_other_directory(self):
        repo=Path(__file__).resolve().parents[1]
        env=dict(os.environ,PYTHONPATH=str(repo))
        p=subprocess.run([sys.executable,'-m','research_flow','--root',str(self.root),'status'],
                         cwd='/tmp',env=env,capture_output=True,text=True)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(json.loads(p.stdout)['mode'],'shadow')

    def test_cli_forum_and_template_commands(self):
        repo=Path(__file__).resolve().parents[1]
        env=dict(os.environ,PYTHONPATH=str(repo))
        for command in [['forum-status'],['forum-index'],['templates']]:
            p=subprocess.run([sys.executable,'-m','research_flow','--root',str(self.root),*command],
                             cwd='/tmp',env=env,capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stderr)
            json.loads(p.stdout)

if __name__=='__main__':unittest.main()
