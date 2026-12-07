"""Scoped research coverage. Economic conclusions require verified FULL job identities.

No platform calls, submission decisions, worker settings or dataset blacklists.
"""
import hashlib
import json
import math
import time
from pathlib import Path
from tools.jobkey import job_key
from tools.signal_strength import target_progress
from .normalization import expression_fields
from .templates import structural_key
from .store import encode

_REQUIRED = ('region','universe','delay','decay','neutralization','truncation','simulationMode')


def _shape(expr):
    return structural_key(expr, expression_fields(expr)['data_fields'])


def _scope(dataset, settings, structure):
    if not isinstance(dataset,str) or not dataset.strip():
        raise ValueError('explicit dataset required')
    if not isinstance(settings,dict) or any(k not in settings or settings[k] is None for k in _REQUIRED):
        raise ValueError('complete effective settings required')
    return dict(dataset=dataset,region=settings['region'],universe=settings['universe'],
                delay=settings['delay'],structure=structure,settings=settings)


def _finite(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


_BASE_CHECKS={'LOW_SHARPE','LOW_FITNESS','LOW_TURNOVER','HIGH_TURNOVER',
              'CONCENTRATED_WEIGHT','LOW_SUB_UNIVERSE_SHARPE'}


def _checked(result):
    checks=result.get('checks')
    required=_BASE_CHECKS
    if not isinstance(checks,list) or not checks:return False
    outcomes={}
    for c in checks:
        if not isinstance(c,dict):return False
        status=c.get('result') or c.get('verdict')
        name=c.get('name')
        if not isinstance(name,str) or not name or name in outcomes:return False
        outcomes[name]=status
    if not required.issubset(outcomes) or any(outcomes[k] not in ('PASS','FAIL') for k in required):return False
    fails=result.get('fails')
    return isinstance(fails,list) and set(fails)=={k for k,v in outcomes.items() if v=='FAIL'}


def _unknown_other(result):
    if not isinstance(result.get('checks'),list):return False
    return any(isinstance(c,dict) and c.get('name') not in _BASE_CHECKS
               and (c.get('result') or c.get('verdict')) not in ('PASS','FAIL','WARNING')
               for c in (result.get('checks') or []))


def _complete(result):
    return bool(result.get('status') in ('OK','REUSED') and result.get('alpha')
                and (result.get('status')!='REUSED' or (result.get('reuse_from') or {}).get('jobkey')==result.get('jobkey'))
                and all(_finite(result.get(k)) for k in ('fitness','sharpe')))


class Learning:
    def __init__(self,store):
        self.s=store
        self.s.con.execute('''CREATE TABLE IF NOT EXISTS learning_proposals(
          jobkey TEXT PRIMARY KEY,task INTEGER,evidence TEXT,body TEXT,created REAL)''')
        self.s.con.commit()
        self._report=None

    def _raw(self,eid):
        self.s.check_evidence([eid])
        row=self.s.con.execute('SELECT path FROM evidence WHERE id=?',(eid,)).fetchone()
        raw=json.loads(Path(row[0]).read_text(encoding='utf-8'))
        return raw.get('record',raw) if isinstance(raw,dict) else raw

    def _rows(self,table):
        if not self.s.con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
            return []
        return [dict(r) for r in self.s.con.execute('SELECT * FROM '+table)]

    def record_proposal(self,task_id,proposal,evidence_id,now=None):
        raw=self._raw(evidence_id)
        if raw!=proposal:
            raise ValueError('proposal must exactly match hashed evidence')
        task=self.s.task(task_id);payload=task['payload']
        inner=proposal.get('proposal',proposal)
        if not isinstance(inner,dict):raise ValueError('structured proposal required')
        settings=payload.get('settings') or proposal.get('settings')
        dataset=payload.get('dataset') or proposal.get('dataset')
        variants=inner.get('variants') or []
        if not isinstance(variants,list) or not variants or any(not isinstance(v,dict) for v in variants):raise ValueError('structured variants required')
        pending=[]
        for v in variants:
            from .tuning_context import changes
            from .settings_catalog import TUNABLE
            effective={**settings,**(v.get('settings') or {})}
            diff=changes(settings,effective)
            if (diff and (len(diff)!=1 or not set(diff)<=TUNABLE)) or v.get('dataset',dataset)!=dataset:
                raise ValueError('variant differs from task effective scope')
            hypothesis={k:v.get(k) or inner.get(k) or proposal.get(k) for k in ('mechanism','changed_axis','falsification')}
            if any(not isinstance(x,str) or not x.strip() for x in hypothesis.values()):
                raise ValueError('mechanism, changed_axis and falsification required')
            expr=v['expr'];scope=_scope(dataset,effective,_shape(expr));key=job_key(expr,effective)
            body=dict(scope=scope,expr=expr,hypothesis=hypothesis,
                      hypothesis_key=hashlib.sha256(encode(hypothesis).encode()).hexdigest(),
                      baseline_expr=inner.get('baseline_expr') or (inner.get('baseline') if isinstance(inner.get('baseline'),dict) else {}).get('expr'),
                      template_id=v.get('template_id') or proposal.get('template_id'))
            pending.append((key,task_id,evidence_id,encode(body),time.time() if now is None else now))
        before=self.s.con.total_changes
        with self.s.con:
            self.s.con.executemany('INSERT OR IGNORE INTO learning_proposals VALUES(?,?,?,?,?)',pending)
        recorded=self.s.con.total_changes-before
        self._report=None
        return dict(recorded=recorded,jobkeys=[r[0] for r in pending])

    def refresh(self,now=None):
        now=time.time() if now is None else now
        groups={};proposals={};ignored=0
        def bucket(scope):
            key=encode(scope)
            if key not in groups:
                groups[key]=dict(scope,proposals=0,hypotheses=[],templates=[],attempts=0,valid=0,
                    technical_missing=0,failures=0,unknown_checks=0,unknown_other_checks=0,controlled=0,
                    improved=0,regressed=0,unchanged=0,cool_until=0)
            return groups[key]
        for row in self._rows('learning_proposals'):
            try:
                raw=self._raw(row['evidence']);body=json.loads(row['body'])
                # Hash integrity is rechecked on every use; invalidated sources contribute nothing.
                if not isinstance(raw,dict):raise ValueError('proposal object required')
                proposals[row['jobkey']]=dict(body,created=row['created'])
                b=bucket(body['scope']);b['proposals']+=1
                if body['hypothesis_key'] not in b['hypotheses']:b['hypotheses'].append(body['hypothesis_key'])
            except (ValueError,KeyError,OSError,TypeError):ignored+=1
        jobs={};results={}
        for row in self._rows('history_results'):
            try:
                r=json.loads(row['body']);rk=(row['plan'],r.get('jobkey'),r.get('job'))
                old=results.get(rk)
                if old and old.get('_conflict'):continue
                if old and _complete(old) and _complete(r):
                    if any(old.get(k)!=r.get(k) for k in ('alpha','fitness','sharpe','fails','checks')):
                        results[rk]={'_conflict':True};continue
                if not old or _complete(r) or not _complete(old):results[rk]=r
            except (ValueError,TypeError):ignored+=1
        for row in self._rows('history_jobs'):
            try:
                j=json.loads(row['body']);settings=j['settings'];expr=(j.get('case') or {}).get('expr') or j.get('expr')
                if settings.get('simulationMode')!='FULL':continue
                key=job_key(expr,settings)
                if key!=j.get('jobkey'):raise ValueError('job identity mismatch')
                dataset=(j.get('case') or {}).get('dataset') or j.get('dataset') or (proposals.get(key,{}).get('scope') or {}).get('dataset')
                scope=_scope(dataset,settings,_shape(expr))
                r=results.get((row['plan'],key,j.get('job')), {})
                valid=bool(r.get('jobkey')==key and r.get('status') in ('OK','REUSED') and r.get('alpha') and all(_finite(r.get(k)) for k in ('fitness','sharpe')))
                if r.get('status')=='REUSED':valid=valid and (r.get('reuse_from') or {}).get('jobkey')==key
                candidate=dict(scope=scope,expr=expr,settings=settings,result=r,valid=valid)
                # A later missing retry cannot erase a complete result.
                if key not in jobs or valid:jobs[key]=candidate
            except (ValueError,KeyError,TypeError):ignored+=1
        for j in jobs.values():
            b=bucket(j['scope']);b['attempts']+=1
            if not j['valid']:b['technical_missing']+=1;continue
            b['valid']+=1;r=j['result']
            b['unknown_other_checks']+=int(_unknown_other(r))
            if _checked(r):b['failures']+=bool(r['fails'])
            else:b['unknown_checks']+=1
        pairs={}
        for f in self._rows('bridge_feedback'):
            try:
                body=self._raw(f['evidence']);rs=body.get('results') or []
                base=next((x for x in rs if x.get('role')=='control'),None)
                if not base:continue
                for v in rs:
                    if v.get('role')!='variant':continue
                    bk=base.get('jobkey');vk=v.get('jobkey');p=proposals.get(vk)
                    if not p or bk==vk or bk not in jobs or vk not in jobs:continue
                    a,z=jobs[bk],jobs[vk]
                    if not a['valid'] or not z['valid'] or a['scope']['dataset']!=z['scope']['dataset']:continue
                    from .tuning_context import changes
                    from .settings_catalog import TUNABLE
                    diff=changes(a['settings'],z['settings'])
                    if diff and (len(diff)!=1 or not set(diff)<=TUNABLE or a['expr']!=z['expr']):continue
                    if p['scope']!=z['scope'] or not p['baseline_expr'] or job_key(p['baseline_expr'],a['settings'])!=bk:continue
                    # The indexed raw result, not model feedback adjectives, determines outcome.
                    ar,zr=a['result'],z['result']
                    if not all(_checked(x) for x in (ar,zr)):continue
                    if set(expression_fields(a['expr'])['data_fields'])!=set(expression_fields(z['expr'])['data_fields']):continue
                    new_fails=bool(set(zr['fails'])-set(ar['fails']))
                    progress=target_progress(ar,zr)
                    improved=not new_fails and (progress or len(zr['fails'])<len(ar['fails']))
                    regression=not improved and (new_fails or zr['fitness']<ar['fitness'] or zr['sharpe']<ar['sharpe'])
                    pairs[(bk,vk)]=(p['scope'],'improved' if improved else 'regressed' if regression else 'unchanged',f['created'])
            except (ValueError,KeyError,TypeError,OSError):ignored+=1
        for scope,outcome,at in pairs.values():
            b=bucket(scope);b['controlled']+=1;b[outcome]+=1
        for b in groups.values():
            negative=[at for scope,outcome,at in pairs.values() if scope=={k:b[k] for k in ('dataset','region','universe','delay','structure','settings')} and outcome!='improved']
            if len(negative)>=2 and not b['improved']:b['cool_until']=max(negative)+86400
        # Registry linkage is a scoped structure match, never an exact-formula claim.
        for t in self._rows('templates'):
            try:
                spec=json.loads(t['body'])
                if not isinstance(spec,dict) or not isinstance(spec.get('expr'),str) or _shape(spec['expr'])!=t.get('shape'):continue
                for b in groups.values():
                    if t.get('shape')!=b['structure'] or any(spec.get(k)!=b[k] for k in ('dataset','region','universe','delay')):continue
                    if t['id'] not in b['templates'] and len(b['templates'])<20:b['templates'].append(t['id'])
                    b['template_association']='SCOPE_AND_STRUCTURE_MATCH_NOT_EXACT_FORMULA'
            except (ValueError,KeyError,TypeError):
                ignored+=1
        self._report=dict(coverage=list(groups.values()),effectiveness=list(groups.values()),
            process_rejections=sum(t['state']=='REJECTED' for t in self.s.tasks()),
            ignored_sources=ignored,submittability_established=False,as_of=now,target_version='USER_DOUBLE_TWO_V1',
            note='用户双2短板目标进步不等于所有指标提升；受控效果仅代表基础指标比较，其他检查可能待核；FULL基础明确PASS且零FAIL后仍须完整当前池本地SC，再核PC；人工提交。')
        return self._report

    def report(self):
        return self._report if self._report is not None else self.refresh()

    def context(self,dataset,settings,limit=5):
        r=self.report()
        rows=[b for b in r['coverage'] if b['dataset']==dataset and b['settings']==settings]
        return dict(coverage=rows[:max(0,limit)],effectiveness=rows[:max(0,limit)],
                    cooldowns=[b for b in rows if b['cool_until']>r['as_of']][:max(0,limit)],
                    submittability_established=False,note=r['note'])

    def selection_penalty(self,task,now=None):
        now=time.time() if now is None else now;r=self.report()
        p=task.get('payload') or {};settings=p.get('settings');dataset=p.get('dataset')
        expr=p.get('expr') or (p.get('base') or {}).get('expr')
        if not expr and p.get('source_evidence'):
            try:
                source=self._raw(p['source_evidence'])
                base=source.get('base') or {}
                expr=base.get('expr') or base.get('expression')
                settings=settings or source.get('settings')
            except (ValueError,KeyError,TypeError,OSError):
                pass
        structure=_shape(expr) if expr else p.get('structure')
        rows=[b for b in r['coverage'] if b['dataset']==dataset and b['settings']==settings]
        if structure:rows=[b for b in rows if b['structure']==structure]
        # No exact structure means no economic cooldown; small bounded fairness rotation only.
        fairness=min(.5,sum(b['proposals'] for b in rows)*.05)
        cooling=bool(structure and any(b['cool_until']>now for b in rows))
        return fairness+(1.0 if cooling else 0.0)
