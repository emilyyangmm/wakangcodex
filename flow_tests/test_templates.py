import tempfile
import sqlite3
import json
from tools.jobkey import job_key
import unittest
from pathlib import Path
from research_flow.store import Store
from research_flow.templates import Templates


def spec(expr='group_rank(ts_delta(eps,20),industry)',fields=None):
    return {'name':'慢变量变化','expr':expr,'fields':fields or ['eps'],
            'dataset':'dsA','region':'USA','universe':'TOP3000','delay':1,
            'mechanism':'盈利预期的变化反映分析师信息逐步进入价格',
            'field_traits':{f:'慢变量、预期存量、季度更新' for f in (fields or ['eps'])},
            'hypothesis':'预期上修后存在延迟反应','falsification':'有效对照中Fitness不改善且风险检查不减则不保留',
            'source':'本地设计，未核验外部原创性'}


class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(tempfile.mkdtemp(prefix='brain-template-'))
        self.s=Store(self.root/'flow.sqlite',self.root);self.addCleanup(self.s.con.close)
        self.t=Templates(self.s)
        (self.root/'30_runs').mkdir(exist_ok=True)
        c=sqlite3.connect(self.root/'30_runs/forum.sqlite')
        c.execute('CREATE TABLE posts(id TEXT PRIMARY KEY,title,created,author,body,url)')
        c.execute("INSERT INTO posts VALUES('1','context','2026-01-01','a','No formulas','https://support.worldquantbrain.com/1')")
        c.commit();c.close()
        from research_flow.forum import Forum
        Forum(self.s).index()

    def test_field_and_window_changes_are_not_structural_innovation(self):
        parent=self.t.register(spec())
        child=self.t.register(spec('group_rank(ts_delta(book,60),industry)',['book']),parent['id'])
        self.assertEqual(child['novelty'],'FIELD_OR_PARAMETER_ONLY')
        self.assertEqual(child['parent'],parent['id'])
        self.assertEqual(child['originality'],'LOCAL_COMPARISON_ONLY')

    def test_mechanism_and_baseline_required_for_structure_change(self):
        parent=self.t.register(spec())
        data=spec('group_rank(ts_mean(eps,20),industry)')
        with self.assertRaises(ValueError):self.t.register(data,parent['id'])
        data.update(change_reason='字段是慢存量，改用水平平滑检验而非差分',changed_axis='structure',
                    control_plan='原差分与新平滑同设置对照，只改一个变量')
        child=self.t.register(data,parent['id'])
        self.assertEqual(child['novelty'],'STRUCTURE_CHANGE')
        self.assertEqual(child['state'],'DRAFT')

    def test_same_proposal_is_idempotent(self):
        a=self.t.register(spec());b=self.t.register(spec())
        self.assertEqual(a['id'],b['id'])
        self.assertEqual(len(self.t.list()),1)

    def test_unreviewed_or_missing_evidence_cannot_promote(self):
        item=self.t.register(spec())
        with self.assertRaises(ValueError):self.t.evaluate(item['id'],[],reviewer='auditor')
        self.assertEqual(self.t.get(item['id'])['state'],'DRAFT')

    def controlled_task(self,item,i,good=True,duplicate=False,baseline_override=None):
        task=self.s.add_task(str(i),'depth','USA/A',{})
        lease=self.s.claim('researcher',now=100+i)
        settings={'region':'USA','universe':'TOP3000','delay':1,'decay':4,
                  'neutralization':'INDUSTRY','truncation':0.08,'simulationMode':'FULL'}
        records=[];eids=[]
        for name,expr,fit,sh,fails in [
            ('baseline','rank(eps)',1.0,1.5,['SUB']),
            ('variant',f'group_rank(ts_delta(eps,{20 if duplicate else 20+i}),industry)',1.3 if good else .5,1.8 if good else .8,[] if good else ['SUB'])]:
            effective=dict(settings,**(baseline_override or {})) if name=='baseline' else settings
            raw={'alpha':name+str(i),'expr':expr,'settings':effective,'fitness':fit,'sharpe':sh,'fails':fails,
                 'jobkey':job_key(expr,effective)}
            path=self.root/f'{i}-{name}.json';path.write_text(json.dumps(raw))
            eids.append(self.s.add_evidence(path));records.append(raw)
        result={'summary':'已审查对照','template_id':item['id'],'controlled':True,
                'control_key':f'pair-{i}','baseline':records[0],'variant':records[1],
                'baseline_evidence':eids[0],'variant_evidence':eids[1]}
        self.s.finish(task,'researcher',result,eids,now=101+i,claim_token=lease['claim_token'])
        self.s.review(task,'auditor',True,'核对对照原始证据',{'evidence':True,'scope':True,'rules':True})
        return task

    def test_changed_effective_settings_cannot_claim_controlled_improvement(self):
        for i,override in enumerate(({'region':'EUR'},{'decay':99},{'simulationMode':'QUICK'})):
            item=self.t.register(spec('group_rank(ts_delta(eps,'+str(50+i)+'),industry)'))
            task=self.controlled_task(item,10+i,baseline_override=override)
            with self.assertRaisesRegex(ValueError,'identical effective settings'):
                self.t.evaluate(item['id'],[task],reviewer='auditor')

    def test_promotion_requires_two_distinct_controlled_improvements(self):
        item=self.t.register(spec())
        ids=[self.controlled_task(item,i) for i in range(2)]
        first=self.t.evaluate(item['id'],ids[:1],reviewer='auditor')
        # All already approved experiments are considered, including unselected ones.
        self.assertEqual(first['state'],'PROMOTED')
        self.assertEqual(first['originality'],'LOCAL_COMPARISON_ONLY')

    def test_duplicate_actual_experiments_are_not_two_controls(self):
        item=self.t.register(spec())
        ids=[self.controlled_task(item,i,duplicate=True) for i in range(2)]
        self.assertEqual(self.t.evaluate(item['id'],ids,reviewer='auditor')['state'],'TESTED')

    def test_unselected_regression_prevents_promotion(self):
        item=self.t.register(spec())
        ids=[self.controlled_task(item,i) for i in range(2)]
        self.controlled_task(item,2,good=False)
        self.assertEqual(self.t.evaluate(item['id'],ids,reviewer='auditor')['state'],'TESTED')

    def test_new_forum_match_blocks_existing_template_promotion(self):
        item=self.t.register(spec());ids=[self.controlled_task(item,i) for i in range(2)]
        c=sqlite3.connect(self.root/'30_runs/forum.sqlite')
        c.execute("UPDATE posts SET body='group_rank(ts_delta(FIELD,20),industry)' WHERE id='1'")
        c.commit();c.close()
        from research_flow.forum import Forum
        Forum(self.s).index()
        with self.assertRaises(ValueError):self.t.evaluate(item['id'],ids,reviewer='auditor')

    def test_parameter_sign_change_is_recorded_without_structure_claim(self):
        parent=self.t.register(spec('rank(eps*2)'))
        child=self.t.register(spec('rank(eps*-2)'),parent['id'])
        self.assertEqual(child['novelty'],'FIELD_OR_PARAMETER_ONLY')

    def test_missing_field_traits_rejected(self):
        data=spec();data['field_traits']={}
        with self.assertRaises(ValueError):self.t.register(data)

    def test_bucket_range_change_is_parameter_iteration(self):
        a=self.t.register(spec('group_rank(eps,bucket(rank(cap),range="0.1,1,0.1"))',['eps','cap']))
        b=self.t.register(spec('group_rank(eps,bucket(rank(cap),range="0.1,1,0.05"))',['eps','cap']),a['id'])
        self.assertEqual(b['novelty'],'FIELD_OR_PARAMETER_ONLY')

    def test_forum_snapshot_update_does_not_change_proposal_identity(self):
        a=self.t.register(spec())
        c=sqlite3.connect(self.root/'30_runs/forum.sqlite')
        c.execute("UPDATE posts SET body='updated unrelated prose' WHERE id='1'")
        c.commit();c.close()
        from research_flow.forum import Forum
        Forum(self.s).index()
        b=self.t.register(spec())
        self.assertEqual(a['id'],b['id'])

    def test_record_audited_proposal_creates_only_draft_lineage(self):
        source=self.root/'historical.json'
        source.write_text(json.dumps({'base':{'expr':'group_rank(ts_delta(eps,20),industry)'}}))
        eid=self.s.add_evidence(source)
        tid=self.s.add_task('proposal','depth','USA/A',{'dataset':'dsA','field':'eps',
            'settings':{'region':'USA','universe':'TOP3000','delay':1},'source_evidence':eid})
        claim=self.s.claim('author',now=100)
        result={'summary':'未模拟提议','kind':'UNSIMULATED_RESEARCH_PROPOSAL','hypothesis':'时窗待检验',
            'proposal':{'variants':[{'expr':'group_rank(ts_delta(eps,60),industry)','fields':['eps'],
                                    'mechanism':'较长窗口假设','changed_axis':'window','falsification':'不改善则不保留'}]}}
        self.s.finish(tid,'author',result,[eid],now=101,claim_token=claim['claim_token'])
        self.s.review(tid,'auditor',True,'仅存档未模拟提议',{'evidence':True,'scope':True,'rules':True})
        lineage=self.t.record_task(tid)
        self.assertEqual(lineage['children'][0]['novelty'],'FIELD_OR_PARAMETER_ONLY')
        self.assertEqual(lineage['children'][0]['state'],'DRAFT')
        self.assertEqual(lineage,self.t.record_task(tid))

    def test_proposed_baseline_is_registered_without_claiming_historical_test(self):
        p=self.root/'catalog-source.json';p.write_text('{"dataset":"dsA"}')
        eid=self.s.add_evidence(p)
        tid=self.s.add_task('new-proposal','breadth','USA/A',{'dataset':'dsA','field':'eps',
            'settings':{'region':'USA','universe':'TOP3000','delay':1},'source_evidence':eid})
        claim=self.s.claim('author',now=100)
        result={'summary':'未模拟方案','kind':'UNSIMULATED_RESEARCH_PROPOSAL','hypothesis':'新机制待验证',
            'proposal':{'baseline_expr':'rank(eps)','variants':[{'expr':'rank(ts_mean(eps,20))','fields':['eps'],
                'mechanism':'跨期均值机制','changed_axis':'structure','falsification':'不改善则否定'}]}}
        self.s.finish(tid,'author',result,[eid],now=101,claim_token=claim['claim_token'])
        self.s.review(tid,'auditor',True,'仅存档假设',{'evidence':True,'scope':True,'rules':True})
        out=self.t.record_task(tid)
        self.assertIn('拟议对照',self.t.get(out['parent'])['body']['source'])
        self.assertEqual(out['children'][0]['novelty'],'STRUCTURE_CHANGE')
        self.assertNotEqual(self.t.get(out['parent'])['state'],'PROMOTED')

if __name__=='__main__':unittest.main()
