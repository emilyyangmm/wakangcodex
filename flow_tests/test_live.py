import json
import tempfile
import unittest
from pathlib import Path
from research_flow.store import Store
from research_flow.live import run_round,repair_round,build_audit_input


class FixtureClient:
    def __init__(self,approve=True):self.approve=approve
    def public_config(self):return {'provider':'fixture-for-offline-tests'}
    def complete(self,system,prompt,max_tokens=2000):
        if '独立审查' in system:
            data={'approve':self.approve,'checks':{'evidence':True,'scope':True,'rules':True},'note':'仅为未模拟研究提议，证据范围相符'}
        else:
            data={'summary':'基于字段说明提出局部研究假设，尚未模拟','scope':'USA/dsA历史目录',
                  'claims_tested':False,'hypothesis':'变化与水平应做基线对照','proposal':{'variants':[]}}
        return {'data':data,'text':json.dumps(data,ensure_ascii=False),'usage':{'input_tokens':10,'output_tokens':10},'model':'fixture'}


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.mkdtemp(prefix='brain-live-'))
        (self.root/'总纲.md').write_text('| U1 | 人工提交 |')
        self.s=Store(self.root/'flow.sqlite',self.root);self.addCleanup(self.s.con.close)
        p=self.root/'source.json';p.write_text('{"dataset":"dsA","field":"eps","status":"historical"}')
        eid=self.s.add_evidence(p)
        self.tid=self.s.add_task('one','depth','USA/A',{'dataset':'dsA','field':'eps','source_evidence':eid})

    def test_diagnosis_is_independent_hash_bound_and_seen_by_research_and_audit(self):
        with self.s.con:
            payload=self.s.task(self.tid)['payload'];payload['diagnosis_required']=True
            self.s.con.execute('UPDATE tasks SET payload=? WHERE id=?',(json.dumps(payload),self.tid))
        calls=[]
        class DiagnosisClient(FixtureClient):
            def complete(self,system,prompt,max_tokens=2000):
                calls.append(system)
                if '诊断Agent' in system:
                    data={'primary_issue':'EXPLORATION','axes':[{'axis':'MECHANISM','reason':'对照水平与变化','falsification':'变化无信息'}],'known_limits':['没有实测失败项']}
                    return {'data':data,'usage':{}}
                body=json.loads(prompt)
                if '独立审查' in system:
                    if 'diagnosis' not in body['original_input']:raise AssertionError('auditor missing diagnosis')
                    return super().complete(system,prompt,max_tokens)
                if 'diagnosis' not in body:raise AssertionError('research missing diagnosis')
                data={'summary':'遵循诊断提出待检验方案','claims_tested':False,'scope':'USA/dsA','known_limits':['未验证'],
                      'hypothesis':'水平可能保留信息','proposal':{'baseline_expr':'rank(eps)','variants':[{'expr':'ts_mean(eps,20)','fields':['eps'],'repair_axis':'MECHANISM','mechanism':'对照长期水平','changed_axis':'MECHANISM','falsification':'无改善'}]}}
                return {'data':data,'usage':{}}
        result=run_round(self.s,DiagnosisClient(),task_id=self.tid)
        self.assertEqual(len(calls),3);self.assertEqual(result['state'],'APPROVED')
        self.assertTrue((Path(result['round_path'])/'diagnosis.json').exists())
        self.s.check_evidence(self.s.task(self.tid)['evidence'])

    def test_compaction_preserves_source_facts_and_user_rules(self):
        from research_flow.live import compact_research_packet
        context={'relevant_rule_clauses':[{'text':'R'*28000}],'historical_source_excerpt':{'base':{'alpha':'a','sharpe':3.4,'fitness':2.41,'checks':[{'name':'LOW_SUB_UNIVERSE_SHARPE','result':'FAIL','value':1.46,'limit':1.47}]}},'forum_references':['F'*2000],'learning_context':{'coverage':'C'*2000},'repair_context':{'review_feedback':'actual issue','prior_proposal':{'variants':[{'expr':'rank(f)'}]},'requirements':'D'*1000},'contract':{'variant_schema':{'expr':'full expression','fields':'actual fields','mechanism':'explanation','changed_axis':'one axis','falsification':'counterevidence'},'dedup_policy':'T'*500,'kind':'UNSIMULATED_RESEARCH_PROPOSAL'}}
        before=json.loads(json.dumps(context))
        text=compact_research_packet(context)
        self.assertLessEqual(len(text.encode()),32000)
        self.assertEqual(context['relevant_rule_clauses'],before['relevant_rule_clauses'])
        self.assertEqual(context['historical_source_excerpt'],before['historical_source_excerpt'])
        self.assertEqual(context['repair_context']['prior_proposal'],before['repair_context']['prior_proposal'])

    def test_local_reference_is_seen_by_research_and_independent_review(self):
        foundation=self.root/'foundation';foundation.mkdir()
        (foundation/'alpha_types.md').write_text('# 类型\n\nRA / ATOM / PPAC / SA 是历史分类说明。\n')
        captured=[]
        class ReferenceClient(FixtureClient):
            def complete(self,system,prompt,max_tokens=2000):
                body=json.loads(prompt)
                material=body['original_input'] if '独立审查' in system else body
                captured.append(material.get('local_knowledge'))
                return super().complete(system,prompt,max_tokens)
        result=run_round(self.s,ReferenceClient(),task_id=self.tid)
        self.assertEqual(result['state'],'APPROVED')
        self.assertEqual(len(captured),2)
        for knowledge in captured:
            self.assertIn('RA / ATOM / PPAC / SA',knowledge['excerpts'][0]['text'])
            self.assertFalse(knowledge['live_verified'])
        task=self.s.task(self.tid)
        self.assertIn(captured[0]['excerpts'][0]['source_evidence'],task['evidence'])
        self.s.check_evidence(task['evidence'])

    def test_fresh_research_and_review_round_persists_without_platform_writes(self):
        result=run_round(self.s,FixtureClient(),role='depth')
        self.assertEqual(result['state'],'APPROVED')
        self.assertEqual(self.s.task(self.tid)['result']['kind'],'UNSIMULATED_RESEARCH_PROPOSAL')
        self.assertEqual(self.s.stats()['lessons'],1)
        self.assertEqual(self.s.stats()['published_directives'],0)
        self.assertFalse(list(self.root.glob('30_runs/smart_*/ai/directives.jsonl')))

    def test_rejected_proposal_not_added_as_verified_memory(self):
        result=run_round(self.s,FixtureClient(False),role='depth')
        self.assertEqual(result['state'],'REJECTED')
        self.assertEqual(self.s.stats()['lessons'],0)

    def test_pause_does_not_call_model(self):
        class NeverCall(FixtureClient):
            def complete(self,*args,**kwargs):raise AssertionError('paused model must not run')
        self.s.pause(True)
        self.assertEqual(run_round(self.s,NeverCall())['state'],'IDLE_OR_PAUSED')

    def test_inputs_and_audit_are_hash_bound_and_offline_not_live_verified(self):
        result=run_round(self.s,FixtureClient(),role='depth')
        self.assertFalse(result['live_verified'])
        self.assertNotEqual(self.s.stats()['model'],'LIVE_ROUND_VERIFIED')
        audit=Path(result['round_path'])/'audit.json'
        audit.write_text('{"approve":true,"forged":true}')
        with self.assertRaises(ValueError):self.s.check_evidence(self.s.task(self.tid)['evidence'])

    def test_all_local_user_clauses_are_supplied_to_closed_workers(self):
        (self.root/'总纲.md').write_text('| U1 | 人工提交 |\n| U8 | 特殊限制不得遗漏 |')
        class RuleCheckingClient(FixtureClient):
            def complete(self,system,prompt,max_tokens=2000):
                if '特殊限制不得遗漏' not in prompt:raise AssertionError('full rule missing')
                return super().complete(system,prompt,max_tokens)
        self.assertEqual(run_round(self.s,RuleCheckingClient())['state'],'APPROVED')

    def test_default_dispatch_balances_breadth_and_depth(self):
        with Store(self.root/'balanced.sqlite',self.root) as s:
            for i in range(3):s.add_task('b'+str(i),'breadth','USA/B'+str(i),{'dataset':'B'+str(i)})
            target=s.add_task('d','depth','USA/D',{'dataset':'D'})
            s.claim('already-working',role='breadth')
            outcome=run_round(s,FixtureClient())
            self.assertEqual(outcome['task_id'],target)

    def test_repair_preserves_rejection_and_uses_feedback_with_cap(self):
        rejected=run_round(self.s,FixtureClient(False),role='depth')
        outcome=repair_round(self.s,FixtureClient(),rejected['task_id'])
        self.assertEqual(outcome['state'],'APPROVED')
        self.assertEqual(self.s.task(self.tid)['state'],'REJECTED')
        child=self.s.task(outcome['task_id'])
        self.assertEqual(child['payload']['repair_of'],self.tid)
        self.assertTrue(child['payload']['review_feedback'])
        with self.assertRaises(ValueError):repair_round(self.s,FixtureClient(),child['id'])

    def test_audit_compacts_duplicate_material_without_dropping_rules_or_proposal(self):
        context={'relevant_rule_clauses':[{'text':'R'*24000}],
                 'forum_references':[{'id':'presearch','title':'X'*3000}],
                 'diagnosis':{'evidence':'e','kind':'UNTESTED_DIAGNOSIS','facts':{'duplicate':'F'*3000},'plan':{'primary_issue':'USER_FITNESS_2','axes':[{'axis':'MECHANISM','reason':'A'*3000,'falsification':'pending'}],'known_limits':'not tested'}}}
        research={'summary':'summary','proposal':{'variants':[{'expr':'rank(f)','fields':['f'],'mechanism':'M'*1000}]},'program_facts':{'version':'v','expression_fields':['F'*3000],'field_declaration_checks':['D'*3000]}}
        data=json.loads(build_audit_input(context,research));self.assertLessEqual(len(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()),32000)
        self.assertEqual(data['original_input']['relevant_rule_clauses'],context['relevant_rule_clauses']);self.assertEqual(data['research']['proposal'],research['proposal'])
        self.assertEqual(data['original_input']['diagnosis']['plan']['known_limits'],'not tested')

    def test_audit_keeps_rules_but_does_not_repeat_obsolete_proposal(self):
        context={'relevant_rule_clauses':[{'text':'用户规则全文'}],
                 'repair_context':{'prior_task':1,'prior_proposal':{'text':'x'*35000},'review_feedback':'补充论坛映射'}}
        prompt=build_audit_input(context,{'summary':'新方案','forum_comparisons':[]})
        self.assertIn('用户规则全文',prompt)
        self.assertIn('补充论坛映射',prompt)
        self.assertLess(len(prompt.encode()),32000)
        self.assertIn('prior_proposal',context['repair_context'])

    def test_control_formula_also_has_deterministic_forum_mapping(self):
        class ControlClient(FixtureClient):
            def complete(self,system,prompt,max_tokens=2000):
                reply=super().complete(system,prompt,max_tokens)
                if '独立审查' in system:
                    data=json.loads(prompt)
                    controls=[x for x in data['research']['forum_comparisons'] if x.get('role')=='control']
                    if len(controls)!=1 or controls[0]['expr']!='rank(eps)':raise AssertionError('control forum evidence missing')
                else:
                    data=json.loads(reply['text']);data['proposal']['baseline_expr']='rank(eps)';reply['text']=json.dumps(data);reply['data']=data
                return reply
        self.assertEqual(run_round(self.s,ControlClient())['state'],'APPROVED')

    def test_current_user_objective_reaches_fresh_workers(self):
        with self.s.con:self.s.con.execute("INSERT INTO config VALUES('research_objective',?)",(json.dumps({'goal':'至少一条结构变化，不能只换窗口'},ensure_ascii=False),))
        class GoalClient(FixtureClient):
            def complete(self,system,prompt,max_tokens=2000):
                if '至少一条结构变化' not in prompt:raise AssertionError('current objective lost')
                return super().complete(system,prompt,max_tokens)
        self.assertEqual(run_round(self.s,GoalClient())['state'],'APPROVED')

    def test_audit_compacts_forum_payload_without_losing_decision_mapping(self):
        context={'relevant_rule_clauses':[{'text':'完整用户规则'}],
                 'task_packet':{'task':{'id':1,'payload':{'dataset':'A'}}},
                 'forum_references':[{'id':'2','title':'论坛帖','url':'https://support.worldquantbrain.com/p','body_excerpt':'x'*35000}]}
        proposal={'summary':'新方案','forum_comparisons':[{'variant_index':1,'expr':'rank(x)','fields':['x'],
            'comparison':{'decision':'AVOID_COPY','matches':[{'post_id':'2','expr':'x'*35000,'evidence_digest':'proof'}]}}]}
        prompt=build_audit_input(context,proposal)
        parsed=json.loads(prompt)
        self.assertLess(len(prompt.encode()),32000)
        self.assertIn('AVOID_COPY',prompt);self.assertIn('proof',prompt)
        self.assertIn('完整用户规则',prompt)
        self.assertIn('rank(x)',prompt)

    def test_audit_does_not_repeat_execution_tokens_or_duplicate_feedback(self):
        context={'relevant_rule_clauses':[{'text':'完整规则'}],
            'task_packet':{'task':{'id':4,'role':'depth','direction':'USA/A','claim_token':'x'*35000,
                                  'payload':{'dataset':'A','review_feedback':'y'*35000}}},
            'repair_context':{'review_feedback':'真实拒因','prior_task':1}}
        text=build_audit_input(context,{'summary':'新方案'})
        self.assertIn('真实拒因',text);self.assertIn('完整规则',text)
        self.assertNotIn('claim_token',text)
        self.assertLess(len(text.encode()),32000)

if __name__=='__main__':unittest.main()
