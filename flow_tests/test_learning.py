import json
import tempfile
import unittest
from pathlib import Path
from research_flow.store import Store
from tools.jobkey import job_key


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='learning-test-'))
        self.s = Store(self.root/'flow.sqlite', self.root)
        self.addCleanup(self.s.con.close)
        from research_flow.learning import Learning
        self.l = Learning(self.s)
        self.settings = dict(region='USA', universe='TOP3000', delay=1, decay=4,
                             neutralization='INDUSTRY', truncation=.08, simulationMode='FULL')
        self.tid = self.s.add_task('a','depth','USA/ds',dict(dataset='ds',settings=self.settings))

    def evidence(self, body, name='e'):
        p=self.root/(name+'.json');p.write_text(json.dumps(body))
        return self.s.add_evidence(p)

    def proposal(self):
        return dict(mechanism='slow revision predicts repricing',changed_axis='window',
                    falsification='same settings fitness fails to improve',
                    proposal=dict(baseline_expr='rank(foo)', variants=[dict(expr='ts_mean(foo,20)')]))

    def test_proposal_hash_scope_dedup_and_process_rejection(self):
        p=self.proposal();eid=self.evidence(p)
        self.l.record_proposal(self.tid,p,eid,now=10)
        self.assertEqual(self.l.record_proposal(self.tid,p,eid,now=20)['recorded'],0)
        report=self.l.refresh(now=30)
        self.assertEqual(report['coverage'][0]['proposals'],1)
        self.assertEqual(report['coverage'][0]['attempts'],0)
        self.s.con.execute("UPDATE tasks SET state='REJECTED' WHERE id=?",(self.tid,));self.s.con.commit()
        self.assertEqual(self.l.refresh()['process_rejections'],1)
        self.assertEqual(self.l.report()['coverage'][0]['failures'],0)
        (self.root/'e.json').write_text('{}')
        with self.assertRaises(ValueError):self.l.record_proposal(self.tid,p,eid)

    def test_missing_hypothesis_rejected(self):
        p=self.proposal();p.pop('falsification')
        with self.assertRaises(ValueError):self.l.record_proposal(self.tid,p,self.evidence(p))

    def history(self,expr,fitness=1,sharpe=2,status='OK',mode='FULL',dataset='ds'):
        settings=dict(self.settings,simulationMode=mode);key=job_key(expr,settings)
        job=dict(job=key,jobkey=key,settings=settings,case=dict(expr=expr,dataset=dataset))
        r=dict(job=key,jobkey=key,status=status,alpha='alpha'+key,fitness=fitness,sharpe=sharpe,fails=[],checks=[dict(name=n,result='PASS') for n in ('LOW_SHARPE','LOW_FITNESS','LOW_TURNOVER','HIGH_TURNOVER','CONCENTRATED_WEIGHT','LOW_SUB_UNIVERSE_SHARPE')])
        self.s.con.execute('CREATE TABLE IF NOT EXISTS history_jobs(plan,jobkey,job,body)')
        self.s.con.execute('CREATE TABLE IF NOT EXISTS history_results(plan,identity,body,source)')
        self.s.con.execute('INSERT INTO history_jobs VALUES(?,?,?,?)',('p',key,key,json.dumps(job)))
        self.s.con.execute('INSERT INTO history_results VALUES(?,?,?,?)',('p',key,json.dumps(r),'fixture'))
        self.s.con.commit();return dict(r,expr=expr,settings=settings)

    def test_target_progress_with_sharpe_drop_is_not_cooled(self):
        base=self.history('rank(foo)',fitness=1.5,sharpe=2.1)
        self.s.con.execute('CREATE TABLE bridge_feedback(handoff,evidence,task,created)')
        for i in range(2):
            expr='ts_mean(foo,'+str(20+i)+')';p=self.proposal();p['proposal']['variants']=[dict(expr=expr)]
            self.l.record_proposal(self.tid,p,self.evidence(p,'p'+str(i)))
            v=self.history(expr,fitness=1.9,sharpe=1.9)
            eid=self.evidence(dict(results=[dict(base,role='control'),dict(v,role='variant')]),'f'+str(i))
            self.s.con.execute('INSERT INTO bridge_feedback VALUES(?,?,?,?)',(str(i),eid,self.tid,100))
        self.s.con.commit();r=self.l.refresh(now=101)
        row=next(x for x in r['coverage'] if x['controlled']==2)
        self.assertEqual(row['improved'],2);self.assertEqual(row['regressed'],0);self.assertEqual(row['cool_until'],0)

    def test_new_basic_failure_blocks_target_progress(self):
        p=self.proposal();self.l.record_proposal(self.tid,p,self.evidence(p))
        a=self.history('rank(foo)',fitness=1.5,sharpe=2.1);z=self.history('ts_mean(foo,20)',fitness=1.9,sharpe=1.9)
        raw={k:v for k,v in z.items() if k not in ('expr','settings')};raw['fails']=['CONCENTRATED_WEIGHT']
        next(c for c in raw['checks'] if c['name']=='CONCENTRATED_WEIGHT')['result']='FAIL'
        self.s.con.execute('UPDATE history_results SET body=? WHERE identity=?',(json.dumps(raw),z['jobkey']))
        self.s.con.execute('CREATE TABLE bridge_feedback(handoff,evidence,task,created)')
        eid=self.evidence(dict(results=[dict(a,role='control'),dict(z,role='variant')]),'f')
        self.s.con.execute('INSERT INTO bridge_feedback VALUES(?,?,?,?)',('x',eid,self.tid,100));self.s.con.commit()
        row=next(x for x in self.l.refresh()['coverage'] if x['controlled'])
        self.assertEqual(row['improved'],0);self.assertEqual(row['regressed'],1)

    def test_full_only_actual_controls_and_temporary_precise_cooldown(self):
        base=self.history('rank(foo)')
        self.history('rank(bar)',mode='QUICK')
        self.history('ts_mean(baz,9)',status='ERROR')
        self.s.con.execute('CREATE TABLE bridge_feedback(handoff,evidence,task,created)')
        for i in range(2):
            expr='ts_mean(foo,'+str(20+i)+')'
            p=self.proposal();p['proposal']['variants']=[dict(expr=expr)]
            eid=self.evidence(p,'p'+str(i));self.l.record_proposal(self.tid,p,eid,now=100)
            v=self.history(expr,fitness=.8)
            body=dict(results=[dict(base,role='control'),dict(v,role='variant')])
            eid=self.evidence(body,'f'+str(i))
            self.s.con.execute('INSERT INTO bridge_feedback VALUES(?,?,?,?)',(str(i),eid,self.tid,100))
        self.s.con.commit()
        r=self.l.refresh(now=101)
        rows=[x for x in r['coverage'] if x['controlled']==2]
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['regressed'],2)
        task=dict(payload=dict(dataset='ds',settings=self.settings,expr='ts_mean(foo,22)'))
        self.assertGreater(self.l.selection_penalty(task,now=101),0)
        self.assertLess(self.l.selection_penalty(task,now=90000),1)
        task['payload']['dataset']='elsewhere'
        self.assertEqual(self.l.selection_penalty(task,now=101),0)
        self.assertFalse(r['submittability_established'])

    def test_variant_scope_and_text_claims_do_not_become_experiments(self):
        p=self.proposal();p['proposal']['variants'][0]['settings']=dict(self.settings,delay=0)
        with self.assertRaises(ValueError):self.l.record_proposal(self.tid,p,self.evidence(p))
        p=self.proposal();p['improved']=True;p['sharpe']=100
        self.l.record_proposal(self.tid,p,self.evidence(p,'claims'))
        r=self.l.refresh()
        self.assertEqual(sum(b['improved'] for b in r['coverage']),0)
        self.assertEqual(sum(b['valid'] for b in r['coverage']),0)

    def test_cross_dataset_control_is_not_comparable(self):
        p=self.proposal();self.l.record_proposal(self.tid,p,self.evidence(p))
        base=self.history('rank(foo)',dataset='other')
        variant=self.history('ts_mean(foo,20)',fitness=2)
        eid=self.evidence(dict(results=[dict(base,role='control'),dict(variant,role='variant')]),'feedback')
        self.s.con.execute('CREATE TABLE bridge_feedback(handoff,evidence,task,created)')
        self.s.con.execute('INSERT INTO bridge_feedback VALUES(?,?,?,?)',('one',eid,self.tid,100))
        self.s.con.commit()
        r=self.l.refresh(now=101)
        self.assertEqual(sum(b['controlled'] for b in r['coverage']),0)

    def test_selection_and_context_reuse_explicit_snapshot(self):
        self.l.refresh(now=100)
        def unexpected(*a,**k):raise AssertionError('unexpected full rescan')
        self.l.refresh=unexpected
        self.l.context('ds',self.settings)
        self.l.selection_penalty(dict(payload=dict(dataset='ds',settings=self.settings)),now=101)

    def test_valid_result_survives_error_retry_but_conflict_is_unknown(self):
        r=self.history('rank(foo)')
        failed=dict(r,status='ERROR');failed.pop('expr');failed.pop('settings')
        self.s.con.execute('INSERT INTO history_results VALUES(?,?,?,?)',('p','retry',json.dumps(failed),'fixture'))
        self.s.con.commit()
        self.assertEqual(self.l.refresh()['coverage'][0]['valid'],1)
        conflict=dict(failed,status='OK',fitness=99)
        self.s.con.execute('INSERT INTO history_results VALUES(?,?,?,?)',('p','conflict',json.dumps(conflict),'fixture'))
        self.s.con.commit()
        self.assertEqual(self.l.refresh()['coverage'][0]['valid'],0)

    def test_unknown_checks_and_different_fields_do_not_establish_controls(self):
        p=self.proposal();p['proposal']['variants'][0]['expr']='ts_mean(bar,20)'
        self.l.record_proposal(self.tid,p,self.evidence(p))
        base=self.history('rank(foo)');v=self.history('ts_mean(bar,20)',fitness=2)
        eid=self.evidence(dict(results=[dict(base,role='control'),dict(v,role='variant')]),'feedback')
        self.s.con.execute('CREATE TABLE bridge_feedback(handoff,evidence,task,created)')
        self.s.con.execute('INSERT INTO bridge_feedback VALUES(?,?,?,?)',('one',eid,self.tid,100))
        self.s.con.commit()
        self.assertEqual(sum(b['controlled'] for b in self.l.refresh()['coverage']),0)
        raw=json.loads(self.s.con.execute('SELECT body FROM history_results LIMIT 1').fetchone()[0])
        raw['checks'][0]['result']='UNKNOWN'
        self.s.con.execute('UPDATE history_results SET body=? WHERE identity=?',(json.dumps(raw),raw['jobkey']))
        self.s.con.commit()
        self.assertGreater(sum(b['unknown_checks'] for b in self.l.refresh()['coverage']),0)

    def test_registry_template_association_requires_scope_and_shape(self):
        self.history('ts_mean(foo,20)')
        proposal=self.proposal();proposal['template_id']='model_claim_only'
        self.l.record_proposal(self.tid,proposal,self.evidence(proposal))
        from research_flow.learning import _shape
        shape=_shape('ts_mean(foo,20)')
        self.s.con.execute('CREATE TABLE templates(id,body,shape)')
        spec=dict(dataset='ds',region='USA',universe='TOP3000',delay=1,expr='ts_mean(bar,99)')
        self.s.con.execute('INSERT INTO templates VALUES(?,?,?)',('matching',json.dumps(spec),shape))
        self.s.con.execute('INSERT INTO templates VALUES(?,?,?)',('other_dataset',json.dumps(dict(spec,dataset='other')),shape))
        self.s.con.execute('INSERT INTO templates VALUES(?,?,?)',('other_delay',json.dumps(dict(spec,delay=0)),shape))
        self.s.con.execute('INSERT INTO templates VALUES(?,?,?)',('other_shape',json.dumps(spec),'not-the-shape'))
        self.s.con.commit()
        row=self.l.refresh()['coverage'][0]
        self.assertEqual(row['templates'],['matching'])
        self.assertEqual(row['valid'],1)
        self.assertEqual(row['template_association'],'SCOPE_AND_STRUCTURE_MATCH_NOT_EXACT_FORMULA')

    def feedback_with_optional_pending(self, required_status='PASS'):
        p=self.proposal();self.l.record_proposal(self.tid,p,self.evidence(p))
        base=self.history('rank(foo)');v=self.history('ts_mean(foo,20)',fitness=2)
        for row in self.s.con.execute('SELECT identity,body FROM history_results').fetchall():
            raw=json.loads(row['body']);raw['checks'].append(dict(name='PROD_CORRELATION',result='PENDING'))
            raw['checks'][0]['result']=required_status
            self.s.con.execute('UPDATE history_results SET body=? WHERE identity=?',(json.dumps(raw),row['identity']))
        eid=self.evidence(dict(results=[dict(base,role='control'),dict(v,role='variant')]),'feedback')
        self.s.con.execute('CREATE TABLE bridge_feedback(handoff,evidence,task,created)')
        self.s.con.execute('INSERT INTO bridge_feedback VALUES(?,?,?,?)',('one',eid,self.tid,100))
        self.s.con.commit()
        return self.l.refresh(now=101)

    def test_optional_pc_pending_allows_only_basic_control_effect(self):
        r=self.feedback_with_optional_pending()
        self.assertEqual(sum(b['controlled'] for b in r['coverage']),1)
        self.assertEqual(sum(b['improved'] for b in r['coverage']),1)
        self.assertEqual(sum(b['unknown_other_checks'] for b in r['coverage']),2)
        self.assertFalse(r['submittability_established'])

    def test_required_unknown_still_blocks_control_effect(self):
        r=self.feedback_with_optional_pending('UNKNOWN')
        self.assertEqual(sum(b['controlled'] for b in r['coverage']),0)
        self.assertEqual(sum(b['unknown_checks'] for b in r['coverage']),2)
