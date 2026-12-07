"""Template lineage and local structural novelty, never a global originality claim."""
import hashlib
import json
import math
import re
import time
from tools.jobkey import tokenize, job_key
from .store import encode
from .normalization import expression_fields


def structural_key(expr,fields):
    tokens=tokenize(expr)
    if not tokens:raise ValueError('empty expression')
    # Preserve field equality relationships: a/a differs from a/b.
    identities={}
    output=[]
    for index,token in enumerate(tokens):
        if token in ['+','-'] and index+1<len(tokens) and re.fullmatch(r'(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?',tokens[index+1]) and (index==0 or tokens[index-1] in ['(',',','=','+','-','*','/','^','**']):
            continue
        if len(token)>2 and token[0] in ['\"',"'"] and token[-1]==token[0] and re.fullmatch(r'[\d\s.,+eE-]+',token[1:-1]) and ',' in token:
            output.append('PARAM_RANGE')
        elif token in fields:
            if token not in identities:identities[token]='FIELD'+str(len(identities))
            output.append(identities[token])
        elif re.fullmatch(r'(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?',token):output.append('PARAM')
        else:output.append(token)
    return hashlib.sha256(encode(output).encode()).hexdigest()


class Templates:
    def __init__(self,store):
        self.s=store
        self.s.con.executescript('''
        CREATE TABLE IF NOT EXISTS templates(id TEXT PRIMARY KEY,parent TEXT,body TEXT,
          shape TEXT,novelty TEXT,state TEXT,originality TEXT,created REAL);
        CREATE TABLE IF NOT EXISTS template_evaluations(id INTEGER PRIMARY KEY,
          template TEXT,tasks TEXT,reviewer TEXT,summary TEXT,created REAL);
        ''')

    def get(self,tid):
        row=self.s.con.execute('SELECT * FROM templates WHERE id=?',(tid,)).fetchone()
        if row is None:raise ValueError('template not found')
        item=dict(row);item['body']=json.loads(item['body']);return item

    def list(self):
        return [self.get(r[0]) for r in self.s.con.execute('SELECT id FROM templates ORDER BY created,id')]

    def register(self,spec,parent=None):
        for key in ['name','expr','dataset','region','universe','mechanism','hypothesis','falsification','source']:
            if not isinstance(spec.get(key),str) or not spec[key].strip():raise ValueError(key+' required')
        if not isinstance(spec.get('delay'),int) or isinstance(spec.get('delay'),bool):raise ValueError('delay required')
        fields=spec.get('fields')
        traits=spec.get('field_traits')
        if not isinstance(fields,list) or not fields or not all(isinstance(f,str) and f for f in fields):
            raise ValueError('explicit fields required')
        if not isinstance(traits,dict) or any(not isinstance(traits.get(f),str) or not traits[f].strip() for f in fields):
            raise ValueError('each field needs economic traits')
        shape=structural_key(spec['expr'],expression_fields(spec['expr'])['data_fields'])
        existing=self.s.con.execute('SELECT id FROM templates WHERE shape=? LIMIT 1',(shape,)).fetchone()
        novelty='KNOWN_LOCAL_STRUCTURE' if existing else 'UNSEEN_IN_LOCAL_REGISTRY'
        if parent:
            p=self.get(parent)
            novelty='FIELD_OR_PARAMETER_ONLY' if p['shape']==shape else 'STRUCTURE_CHANGE'
            if novelty=='STRUCTURE_CHANGE' and not all(spec.get(k) for k in ['change_reason','changed_axis','control_plan']):
                raise ValueError('structure change requires reason, axis and baseline control plan')
        proposal_identity=encode({'spec':spec,'parent':parent})
        # Novelty is assessed against both local lineage and indexed public templates.
        from .forum import Forum
        forum_check=Forum(self.s).compare(spec['expr'],fields)
        spec=dict(spec,forum_check=forum_check,parameter_direction_note='参数符号改变单独复核信号方向，不算结构创新')
        initial='FORUM_REVIEW_PENDING' if forum_check['decision'] in ['AVOID_COPY','REVIEW_SIMILARITY'] else 'DRAFT'
        tid=hashlib.sha256(proposal_identity.encode()).hexdigest()[:24]
        with self.s.con:
            self.s.con.execute('INSERT OR IGNORE INTO templates VALUES(?,?,?,?,?,?,?,?)',
                (tid,parent,encode(spec),shape,novelty,initial,'LOCAL_COMPARISON_ONLY',time.time()))
        return self.get(tid)

    def evaluate(self,tid,tasks,reviewer):
        template=self.get(tid)
        from .forum import Forum
        forum=Forum(self.s)
        current=forum.compare(template['body']['expr'],template['body']['fields'])
        if current['decision'] in ['AVOID_COPY','REVIEW_SIMILARITY']:
            with self.s.con:self.s.con.execute("UPDATE templates SET state='FORUM_REVIEW_PENDING' WHERE id=?",(tid,))
            raise ValueError('current forum similarity unresolved; redesign before promotion')
        if not tasks or not reviewer:raise ValueError('reviewer and evidence tasks required')
        requested=set(tasks)
        # Include all approved experiments for this version, not a hand-picked subset.
        records=[t for t in self.s.tasks() if t['state']=='APPROVED' and (t['result'] or {}).get('template_id')==tid]
        if not requested.issubset({t['id'] for t in records}):raise ValueError('matching approved tasks required')
        controls={}
        for t in records:
            if reviewer==t['owner']:raise ValueError('independent reviewer required')
            self.s.check_evidence(t['evidence'])
            r=t['result']
            if r.get('controlled') is not True:raise ValueError('explicit controlled experiment required')
            actual=[]
            for side in ['baseline','variant']:
                eid=r.get(side+'_evidence')
                if eid not in t['evidence']:raise ValueError('raw baseline/variant evidence must be attached')
                row=self.s.con.execute('SELECT path FROM evidence WHERE id=?',(eid,)).fetchone()
                from pathlib import Path
                raw=json.loads(Path(row[0]).read_text(encoding='utf-8'))
                if isinstance(raw,dict) and 'record' in raw:raw=raw['record']
                if not isinstance(raw,dict):raise ValueError('raw experiment object required')
                settings=raw.get('settings')
                if not isinstance(settings,dict) or not all(k in settings for k in ['region','universe','delay','decay','neutralization','truncation','simulationMode']):
                    raise ValueError('raw effective settings required')
                if not isinstance(raw.get('expr'),str) or not raw.get('alpha') or raw.get('jobkey')!=job_key(raw['expr'],settings):
                    raise ValueError('raw experiment identity mismatch')
                if not all(isinstance(raw.get(k),(int,float)) and not isinstance(raw[k],bool) and math.isfinite(raw[k]) for k in ['fitness','sharpe']):
                    raise ValueError('finite actual metrics required')
                if not isinstance(raw.get('fails'),list) or not all(isinstance(x,str) for x in raw['fails']):
                    raise ValueError('known failure set required')
                reported=r.get(side)
                if not isinstance(reported,dict) or any(reported.get(k)!=raw[k] for k in ['fitness','sharpe','fails','jobkey']):
                    raise ValueError('reported metrics disagree with original evidence')
                actual.append(raw)
            baseline,variant=actual
            if baseline['settings'] != variant['settings']:
                raise ValueError('controlled baseline and variant require identical effective settings')
            if baseline['jobkey']==variant['jobkey']:raise ValueError('baseline and variant are the same experiment')
            if any(variant['settings'][k]!=template['body'][k] for k in ['region','universe','delay']):
                raise ValueError('variant outside template scope')
            if structural_key(variant['expr'],expression_fields(variant['expr'])['data_fields'])!=template['shape']:
                raise ValueError('variant does not test registered template structure')
            identity=(baseline['jobkey'],variant['jobkey'])
            no_new_failures=not(set(variant['fails'])-set(baseline['fails']))
            better=(len(variant['fails'])<len(baseline['fails']) or
                    (variant['fitness']>=baseline['fitness']+0.05 and variant['sharpe']>=baseline['sharpe']))
            success=bool(no_new_failures and better and not r.get('counterexample'))
            # Conflicting repeats of a pair remain a counterexample.
            controls[identity]=controls.get(identity,True) and success
        improved=sum(controls.values())
        has_regression=improved<len(controls)
        ready=forum.info()['index_status']=='CURRENT_LOCAL_SNAPSHOT'
        state='PROMOTED' if len(controls)>=2 and not has_regression and ready else 'TESTED'
        summary={'controls':len(controls),'improved':improved,'regression':has_regression,
                 'forum_index_status':forum.info()['index_status']}
        with self.s.con:
            self.s.con.execute('UPDATE templates SET state=? WHERE id=?',(state,tid))
            self.s.con.execute('INSERT INTO template_evaluations(template,tasks,reviewer,summary,created) VALUES(?,?,?,?,?)',
                (tid,encode(sorted(t['id'] for t in records)),reviewer,encode(summary),time.time()))
        return dict(self.get(tid),evaluation=summary)

    def record_task(self,task_id):
        """Record an audited, untested proposal as a parent + draft children."""
        from pathlib import Path
        from .knowledge import Knowledge
        task=self.s.task(task_id)
        if task['state']!='APPROVED' or (task['result'] or {}).get('kind')!='UNSIMULATED_RESEARCH_PROPOSAL':
            raise ValueError('approved unsimulated proposal required')
        self.s.check_evidence(task['evidence'])
        result=task['result'];payload=task['payload'];source=payload.get('source_evidence')
        row=self.s.con.execute('SELECT path FROM evidence WHERE id=?',(source,)).fetchone()
        if row is None:raise ValueError('historical baseline evidence missing')
        raw=json.loads(Path(row[0]).read_text(encoding='utf-8'))
        raw=raw.get('record',raw)
        base=raw.get('base') or {}
        expression=base.get('expr') or base.get('expression')
        proposed_reference=False
        if not isinstance(expression,str):
            proposal=result.get('proposal') or {}
            expression=proposal.get('baseline_expr')
            if not expression and isinstance(proposal.get('baseline'),dict):expression=proposal['baseline'].get('expr')
            proposed_reference=True
        if not isinstance(expression,str) or not expression.strip():raise ValueError('historical or explicitly proposed baseline expression missing')
        variants=(result.get('proposal') or {}).get('variants') or []
        if not variants:raise ValueError('no structured variants to record')
        fields=sorted({f for v in variants for f in expression_fields(v['expr'])['data_fields']} | set(expression_fields(expression)['data_fields']))
        if not fields:raise ValueError('explicit variant fields required')
        knowledge=Knowledge(self.s.root)
        traits={}
        for field in fields:
            meta=knowledge.fields(field,region=(payload.get('settings') or raw.get('settings') or {}).get('region'),dataset=payload.get('dataset'),limit=5)
            exact=next((r for r in meta if r['field']==field),None)
            traits[field]=('历史目录说明，语义和更新频率仍需核验：'+str(exact.get('description',''))) if exact else '分组或辅助字段；经济含义、覆盖与实时可用性尚未核验'
        settings=payload.get('settings') or raw.get('settings') or {}
        common={'dataset':payload.get('dataset','UNKNOWN'),'region':settings.get('region','UNKNOWN'),
                'universe':settings.get('universe','UNKNOWN'),'delay':settings.get('delay',-1),
                'hypothesis':str(result.get('hypothesis','未验证假设')),
                'falsification':'按单变量对照检查预测力及稳健性；尚未模拟，不作收益结论',
                'source':'研究任务'+str(task_id)+'；'+('拟议对照，非历史实测；' if proposed_reference else '历史原式；')+'来源证据'+str(source)+'；未模拟'}
        parent=self.register(dict(common,name=('拟议对照-' if proposed_reference else '历史基线-')+str(task_id),expr=expression,fields=expression_fields(expression)['data_fields'],field_traits={f:traits[f] for f in expression_fields(expression)['data_fields']},
                mechanism='历史原式作为对照，经济机制与时点可得性尚待验证'))
        children=[]
        for index,v in enumerate(variants):
            if not isinstance(v,dict) or not v.get('expr') or not v.get('fields'):continue
            child=self.register(dict(common,name='研究变体-'+str(task_id)+'-'+str(index+1),expr=v['expr'],fields=v['fields'],
                field_traits={f:traits.get(f,'字段特性待核验') for f in v['fields']},
                mechanism=v.get('mechanism','机制待核验'),change_reason=v.get('mechanism','变更原因待核验'),
                changed_axis=v.get('changed_axis','变化维度待核验'),
                falsification=v.get('falsification',common['falsification']),
                control_plan=str((result.get('proposal') or {}).get('comparison','与原式同设置对照，未执行'))),parent['id'])
            children.append({'id':child['id'],'novelty':child['novelty'],'state':child['state']})
        return {'task_id':task_id,'parent':parent['id'],'children':children,'all_unsimulated':True}
