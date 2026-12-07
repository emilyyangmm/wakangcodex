import tempfile
import unittest
from pathlib import Path
from research_flow.store import Store


class StoreTests(unittest.TestCase):
    def setUp(self):
        # Preserve test artifacts: user prohibits bulk deletion.
        self.root = Path(tempfile.mkdtemp(prefix='brain-flow-'))
        self.db = self.root / 'flow.sqlite'
        self.s = Store(self.db, self.root)
        self.addCleanup(self.s.con.close)
        self.source = self.root / 'result.json'
        self.source.write_text('{"sharpe":2.1}')

    def test_idempotent_enqueue_and_expired_lease_recovery(self):
        a = self.s.add_task('one', 'depth', 'USA/ds/f', {'goal':'fix sub'})
        self.assertEqual(a, self.s.add_task('one', 'depth', 'USA/ds/f', {}))
        t = self.s.claim('worker-a', now=100, lease=10)
        self.assertEqual(t['id'], a)
        self.assertIsNone(self.s.claim('worker-b', now=105))
        other = Store(self.db, self.root)
        self.addCleanup(other.con.close)
        t2 = other.claim('worker-b', now=111)
        self.assertEqual(t2['owner'], 'worker-b')
        with self.assertRaises(ValueError):
            self.s.finish(a, 'worker-a', {'summary':'stale'}, [], now=112, claim_token=t['claim_token'])
        self.assertEqual(len(self.s.tasks()), 1)

    def test_evidence_required_independent_review_and_tamper_detection(self):
        tid = self.s.add_task('one', 'depth', 'USA/ds/f', {})
        self.s.claim('author', now=100, lease=100)
        with self.assertRaises(ValueError):
            self.s.finish(tid, 'author', {'summary':'unsupported'}, [], now=101, claim_token=self.s.task(tid)['claim_token'])
        eid = self.s.add_evidence(self.source)
        self.s.finish(tid, 'author', {'summary':'observed only'}, [eid], now=101, claim_token=self.s.task(tid)['claim_token'])
        with self.assertRaises(ValueError):
            self.s.review(tid, 'author', True, 'self approval')
        self.source.write_text('changed')
        with self.assertRaises(ValueError):
            self.s.review(tid, 'reviewer', True, 'looks fine')
        self.assertEqual(self.s.tasks()[0]['state'], 'REVIEW_PENDING')

    def test_review_is_not_application_and_requires_explicit_checks(self):
        tid = self.s.add_task('one', 'depth', 'USA/ds/f', {})
        self.s.claim('author', now=100)
        eid = self.s.add_evidence(self.source)
        self.s.finish(tid, 'author', {'summary':'evidence checked'}, [eid], now=101, claim_token=self.s.task(tid)['claim_token'])
        with self.assertRaises(ValueError):
            self.s.review(tid, 'reviewer', True, 'ok')
        checks = {'evidence':True, 'scope':True, 'rules':True}
        self.s.review(tid, 'reviewer', True, '原始结果与范围已核对', checks)
        self.assertEqual(self.s.tasks()[0]['state'], 'APPROVED')
        self.assertEqual(self.s.stats()['published_directives'], 0)

    def test_pause_survives_reopen(self):
        self.s.add_task('one', 'breadth', 'USA/a', {})
        self.s.pause(True)
        with Store(self.db, self.root) as other:
            self.assertIsNone(other.claim('a'))
        self.s.pause(False)
        self.assertIsNotNone(self.s.claim('a'))

    def test_rotation_and_cooling_do_not_blacklist_dataset(self):
        self.s.add_task('a1', 'depth', 'USA/A/f/level', {})
        self.s.add_task('a2', 'depth', 'USA/A/f/level', {})
        self.s.add_task('b', 'breadth', 'USA/B/g/level', {})
        a = self.s.claim('w', now=100, lease=100000)
        self.assertEqual(a['key'], 'a1')
        b = self.s.claim('w2', now=101, lease=100000)
        self.assertEqual(b['key'], 'b')
        self.s.record_round('USA/A/f/level', improved=False, valid=False, now=102)
        self.s.record_round('USA/A/f/level', improved=False, valid=True, now=103)
        self.s.record_round('USA/A/f/level', improved=False, valid=True, now=104)
        self.assertIsNone(self.s.claim('w3', now=105))
        self.assertEqual(self.s.claim('w3', now=86505)['key'], 'a2')

    def test_evidence_cannot_escape_project(self):
        with self.assertRaises(ValueError):
            self.s.add_evidence(Path('/etc/hosts'))

    def test_claims_are_atomic_between_connections(self):
        from concurrent.futures import ThreadPoolExecutor
        self.s.add_task('one', 'depth', 'USA/a', {})
        def claim(i):
            with Store(self.db, self.root) as s:
                return s.claim('w'+str(i), now=100)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, [1,2]))
        self.assertEqual(sum(x is not None for x in results), 1)

    def test_lesson_needs_verified_task_and_two_distinct_controls(self):
        with self.assertRaises(ValueError):
            self.s.add_lesson('未核实', 'USA', [], kind='LESSON')

    def test_lesson_promotion_requires_two_independently_reviewed_controls(self):
        ids=[]
        for i in range(2):
            tid=self.s.add_task(str(i),'depth','USA/A/eps',{})
            self.s.claim('author',now=100+i)
            eid=self.s.add_evidence(self.source)
            self.s.finish(tid,'author',{'summary':'实测结果','controlled':True,'control_key':str(i)},[eid],now=101+i, claim_token=self.s.task(tid)['claim_token'])
            self.s.review(tid,'auditor',True,'对照已核对',{'evidence':True,'scope':True,'rules':True})
            ids.append(tid)
        with self.assertRaises(ValueError):self.s.add_lesson('经验','USA',ids[:1],kind='LESSON')
        lid=self.s.add_lesson('两组对照的局部经验','USA',ids,kind='LESSON')
        self.assertIsInstance(lid,int)

    def test_same_owner_old_lease_token_cannot_finish(self):
        tid=self.s.add_task('one','depth','USA/A',{})
        first=self.s.claim('worker',now=100,lease=10)
        second=self.s.claim('worker',now=111,lease=100)
        eid=self.s.add_evidence(self.source)
        self.assertNotEqual(first['claim_token'],second['claim_token'])
        with self.assertRaises(ValueError):
            self.s.finish(tid,'worker',{'summary':'旧进程'},[eid],now=112,claim_token=first['claim_token'])

    def test_different_fields_do_not_hide_repeated_dataset(self):
        self.s.add_task('a1','depth','USA/TOP3000/1/A/f1',{'dataset':'A'})
        self.s.add_task('a2','depth','USA/TOP3000/1/A/f2',{'dataset':'A'})
        self.s.add_task('b1','depth','USA/TOP3000/1/B/f3',{'dataset':'B'})
        self.assertEqual(self.s.claim('w1',now=100)['key'],'a1')
        self.assertEqual(self.s.claim('w2',now=101)['key'],'b1')

    def test_targeted_repair_claim_does_not_take_unrelated_task(self):
        self.s.add_task('old','breadth','USA/A',{})
        target=self.s.add_task('repair','breadth','USA/B',{})
        self.assertEqual(self.s.claim('repair-worker',task_id=target)['id'],target)
        self.assertEqual(self.s.tasks()[0]['state'],'QUEUED')

if __name__ == '__main__':
    unittest.main()
