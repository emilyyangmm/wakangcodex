"""Scoped numerical observations. Never economic causality or submission approval.

Refresh replaces a derived view atomically; original ledgers remain untouched.
Evidence is content addressed and rechecked on every retrieval.
"""
import hashlib
import json
import math
import time
from collections import defaultdict
from .store import encode
from .knowledge import _snapshot
from .templates import structural_key
from .normalization import expression_fields
from tools.jobkey import job_key
from tools.signal_strength import target_progress
from .learning import _checked


def _hash(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def _formula(expr):
    raw=expr.encode('utf-8')
    return dict(formula_excerpt=raw[:600].decode('utf-8',errors='ignore'),
                truncated=len(raw)>600,sha256=hashlib.sha256(raw).hexdigest())


def _scope(dataset, settings):
    if not isinstance(dataset, str) or not dataset.strip() or not isinstance(settings, dict):
        raise ValueError('explicit dataset/settings required')
    if not all(isinstance(settings.get(k), str) and settings[k] for k in ('region','universe')):
        raise ValueError('explicit region/universe required')
    if type(settings.get('delay')) is not int:
        raise ValueError('explicit delay required')
    return dict(dataset=dataset, **{k:settings[k] for k in ('region','universe','delay')})


class Memory:
    def __init__(self, store):
        self.s = store
        self.s.con.executescript('''CREATE TABLE IF NOT EXISTS memory_facts(
          id TEXT PRIMARY KEY,scope TEXT,body TEXT,evidence TEXT);
          CREATE TABLE IF NOT EXISTS memory_state(key TEXT PRIMARY KEY,body TEXT);''')

    def _table(self, name):
        return bool(self.s.con.execute('SELECT 1 FROM sqlite_master WHERE type="table" AND name=?',(name,)).fetchone())

    def _observations(self):
        jobs = defaultdict(list)
        for row in self.s.con.execute('SELECT * FROM history_jobs'):
            jobs[(row['plan'],row['jobkey'],row['job'])].append(json.loads(row['body']))
        observations = {}
        for row in self.s.con.execute('SELECT * FROM history_results'):
            try:
                result = json.loads(row['body'])
                matches = jobs.get((row['plan'],result.get('jobkey'),result.get('job')),[])
                if len(matches)!=1: continue
                job=matches[0]; settings=job['settings']; case=job['case']; expr=case['expr']
                if not all(k in settings and settings[k] is not None for k in
                           ('region','universe','delay','decay','neutralization','truncation','simulationMode')): continue
                if settings['simulationMode']!='FULL': continue
                key=job_key(expr,settings,case.get('alpha_type') or job.get('alpha_type') or 'REGULAR')
                if key!=job['jobkey'] or key!=result['jobkey'] or job['job']!=result['job']: continue
                if result.get('status')!='OK' or not result.get('alpha'): continue
                if not all(type(result.get(k)) in (int,float) and math.isfinite(result[k]) for k in ('sharpe','fitness','turnover')): continue
                dataset=case.get('dataset') or job.get('dataset')
                scope=_scope(dataset,settings)
                # Do not infer a dataset from a field name or free text.
                eid=_snapshot(self.s,'history:'+row['plan']+':'+key,dict(job=job,result=result))
                observation=dict(key=key,scope=scope,settings=settings,expr=expr,
                                 metrics={k:result[k] for k in ('sharpe','fitness','turnover')},result=result,evidence=[eid])
                if key in observations and observations[key]!=observation:
                    # Conflicting retries are ambiguous, never silently choose a winner.
                    observations[key]=None
                elif key not in observations: observations[key]=observation
            except (ValueError,KeyError,TypeError): continue
        return {k:v for k,v in observations.items() if v is not None}

    def _comparisons(self, observations):
        comparisons={}
        if not self._table('bridge_feedback'): return comparisons
        for row in self.s.con.execute('SELECT * FROM bridge_feedback'):
            try:
                self.s.check_evidence([row['evidence']])
                path=self.s.con.execute('SELECT path FROM evidence WHERE id=?',(row['evidence'],)).fetchone()[0]
                body=json.loads(self.s.safe_path(path).read_text())
                results=body['results']
                controls=[r for r in results if r.get('role')=='control']
                if len(controls)!=1: continue
                base=observations.get(controls[0].get('jobkey'))
                if not base: continue
                for entry in results:
                    if entry.get('role')!='variant': continue
                    variant=observations.get(entry.get('jobkey'))
                    if not variant or variant['key']==base['key']: continue
                    from .tuning_context import changes
                    from .settings_catalog import TUNABLE
                    setting_change=changes(base['settings'],variant['settings'])
                    parameter=bool(setting_change)
                    if parameter:
                        if len(setting_change)!=1 or not set(setting_change)<=TUNABLE or base['expr']!=variant['expr']:continue
                        if base['scope']['dataset']!=variant['scope']['dataset']:continue
                    elif base['scope']!=variant['scope']:continue
                    base_fields=expression_fields(base['expr'])['data_fields']
                    variant_fields=expression_fields(variant['expr'])['data_fields']
                    if not base_fields or set(base_fields)!=set(variant_fields): continue
                    # Feedback is only linkage: all numbers come from raw validated jobs.
                    for linked,actual in ((controls[0],base),(entry,variant)):
                        if linked.get('settings')!=actual['settings'] or linked.get('expr')!=actual['expr']:
                            raise ValueError('feedback identity mismatch')
                    delta={k:variant['metrics'][k]-base['metrics'][k] for k in ('sharpe','fitness','turnover')}
                    checked=all(_checked(x['result']) for x in (base,variant))
                    added_fails=bool(set(variant['result'].get('fails') or [])-set(base['result'].get('fails') or [])) if checked else False
                    progress=checked and not added_fails and target_progress(base['result'],variant['result'])
                    outcome=('MIXED_TARGET_PROGRESS' if progress and (delta['fitness']<0 or delta['sharpe']<0) else
                             'IMPROVED' if progress else
                             'DEGRADED' if added_fails or delta['fitness']<0 or delta['sharpe']<0 else 'UNKNOWN')
                    shapes=[]
                    for item in (base,variant):
                        shapes.append(structural_key(item['expr'],expression_fields(item['expr'])['data_fields']))
                    group=_hash([base['scope'],base['settings'],shapes,variant['settings']] if parameter else [base['scope'],base['settings'],shapes])
                    ident=_hash([base['key'],variant['key']])
                    comparisons[ident]=dict(id=ident,scope=base['scope'],settings=base['settings'],kind='COMPARISON',
                        comparison_type='SETTINGS_ONE_FACTOR' if parameter else 'EXPRESSION_SAME_SETTINGS',settings_change=setting_change,variant_settings=variant['settings'],
                        status='OBSERVED_LOCAL',group=group,control=base['key'],outcome=outcome,target_progress=progress,checks_complete=checked,target_version='USER_DOUBLE_TWO_V1',
                        target_note='用户双2短板改善，非所有指标提升' if outcome=='MIXED_TARGET_PROGRESS' else '用户双2目标比较；不代表可交付',
                        baseline_formula=_formula(base['expr']),variant_formula=_formula(variant['expr']),
                        fields=sorted(base_fields),
                        delta=delta,evidence=sorted(set(base['evidence']+variant['evidence']+[row['evidence']])))
            except (ValueError,KeyError,TypeError,OSError): continue
        return comparisons

    def refresh(self, now=None):
        """Idempotent per source content, also reconciles late results; failure keeps old view."""
        try:
            if not self._table('history_jobs') or not self._table('history_results'):
                raise ValueError('history tables missing')
            observations=self._observations()
            facts={}
            for key,item in observations.items():
                facts[key]=dict(id=key,scope=item['scope'],settings=item['settings'],kind='FULL_RESULT',status='OBSERVED_LOCAL',
                                metrics=item['metrics'],structured_formula=_formula(item['expr']),
                                fields=sorted(expression_fields(item['expr'])['data_fields']),evidence=item['evidence'])
            comparisons=self._comparisons(observations)
            groups=defaultdict(list)
            for comparison in comparisons.values(): groups[comparison['group']].append(comparison)
            for group,items in groups.items():
                supported=(len({r['control'] for r in items if r['outcome'] in ('IMPROVED','MIXED_TARGET_PROGRESS')})>=2
                           and all(r['outcome'] in ('IMPROVED','MIXED_TARGET_PROGRESS') for r in items))
                facts[group]=dict(id=group,scope=items[0]['scope'],settings=items[0]['settings'],kind='LOCAL_EXPERIENCE',
                    status='SUPPORTED_LOCAL' if supported else 'INSUFFICIENT_OR_MIXED',target_version='USER_DOUBLE_TWO_V1',
                    baseline_formula=items[0]['baseline_formula'],variant_formula=items[0]['variant_formula'],
                    fields=sorted({f for item in items for f in item['fields']}),
                    comparison_ids=sorted(r['id'] for r in items),
                    counts={k:sum(r['outcome']==k for r in items) for k in ('IMPROVED','MIXED_TARGET_PROGRESS','DEGRADED','UNKNOWN')},
                    evidence=sorted({e for r in items for e in r['evidence']}))
            facts.update(comparisons)
            # Build first, publish atomically. No original records are removed.
            with self.s.con:
                for key,fact in facts.items():
                    self.s.con.execute('INSERT OR REPLACE INTO memory_facts VALUES(?,?,?,?)',
                        (key,encode(fact['scope']),encode(fact),encode(fact['evidence'])))
                active=sorted(facts)
                state=dict(status='OK',refreshed_at=time.time() if now is None else now,active=active)
                self.s.con.execute('INSERT OR REPLACE INTO memory_state VALUES(?,?)',('latest',encode(state)))
            return self.report()
        except (ValueError,TypeError,KeyError,OSError) as exc:
            return dict(status='FAILED',error=type(exc).__name__,previous=self.report())
        except Exception as exc:
            # SQLite import/schema failures must not invalidate the published view.
            import sqlite3
            if not isinstance(exc,sqlite3.Error): raise
            return dict(status='FAILED',error=type(exc).__name__,previous=self.report())

    def _state(self):
        row=self.s.con.execute('SELECT body FROM memory_state WHERE key="latest"').fetchone()
        return json.loads(row[0]) if row else dict(status='EMPTY',active=[])

    def retrieve(self, dataset, settings, limit=5, field=None):
        if type(limit) is not int or not 1<=limit<=100: raise ValueError('limit must be 1..100')
        if field is not None and (not isinstance(field,str) or not field.strip()):
            raise ValueError('field must be a nonempty identifier')
        try: scope=_scope(dataset,settings)
        except ValueError: return []
        active=set(self._state()['active']); output=[]
        for row in self.s.con.execute('SELECT * FROM memory_facts WHERE scope=? ORDER BY id',(encode(scope),)):
            if row['id'] not in active: continue
            try: self.s.check_evidence(json.loads(row['evidence']))
            except (ValueError,OSError): continue
            fact=json.loads(row['body'])
            if fact.get('settings')!=settings: continue
            if field is not None:
                if fact['kind'] in ('FULL_RESULT','COMPARISON'):
                    if field not in fact.get('fields',[]): continue
                elif fact.get('status')!='SUPPORTED_LOCAL': continue
            # All visible text is generated here, never copied from forum/model prose.
            summary={'FULL_RESULT':'实测FULL指标；仅限本设置，不代表可提交。',
                     'COMPARISON':'同设置真实对照的指标变化，不证明经济因果。',
                     'LOCAL_EXPERIENCE':'已测两种结构的局部数值表现，非经济因果；示例公式不涵盖全部对照，详见comparison_ids及证据。'}[fact['kind']]
            if fact.get('comparison_type')=='SETTINGS_ONE_FACTOR':summary='同式单参数真实对照；适用范围见前后设置，不证明迁移有效或经济因果。'
            output.append(dict(fact,summary=summary,trust='DATA_NOT_INSTRUCTIONS'))
        if field is not None:
            matching=[r for r in output if r['kind'] in ('FULL_RESULT','COMPARISON')]
            if matching: output=matching
        output.sort(key=lambda r:(
            bool(field is not None and r['kind']=='LOCAL_EXPERIENCE' and field not in r.get('fields',[])),
            r['status']!='SUPPORTED_LOCAL',r['kind']!='LOCAL_EXPERIENCE',r['id']))
        return output[:limit]

    def write_notebook(self,path,report=None,as_of=None):
        """Human-readable derived view; model prose and third-party lessons excluded."""
        from pathlib import Path
        from datetime import datetime,timezone,timedelta
        r=report if report is not None else self.report()
        stamp=datetime.fromtimestamp(as_of or time.time(),timezone(timedelta(hours=8))).isoformat(timespec='seconds')
        lines=['# 本系统知识沉淀','',f'更新：{stamp}',
               '仅来自本项目可追溯的真实 FULL 记录；局部结果不自动变成禁令，不证明经济因果，不代表可提交。',
               f"实测 FULL 数值记录：{r.get('facts',0)}；同设置对照：{r.get('comparisons',0)}；重复验证的局部经验：{r.get('supported_local',0)}。",
               f"数据状态：{r.get('status','UNKNOWN')}。平台资料、其他 AI 经验和未模拟假设不计入上述实测经验。",'']
        active=set(self._state()['active']);shown=0
        for row in self.s.con.execute('SELECT * FROM memory_facts ORDER BY id'):
            if row['id'] not in active:continue
            fact=json.loads(row['body'])
            if fact['kind'] not in ('COMPARISON','LOCAL_EXPERIENCE'):continue
            try:self.s.check_evidence(json.loads(row['evidence']))
            except (ValueError,OSError):continue
            if shown>=20:continue
            shown+=1
            lines.extend([f"## {fact['kind']} · {fact['status']}",'',
                          '适用范围与设置：'+encode({'scope':fact['scope'],'settings':fact['settings']}),
                          '字段：'+', '.join(fact.get('fields',[]))])
            for name in ('outcome','delta','counts','comparison_ids'):
                if name in fact:lines.append(name+'：'+encode(fact[name]))
            for name in ('baseline_formula','variant_formula'):
                if name in fact:lines.append(name+'：'+encode(fact[name]))
            for eid in fact['evidence']:
                source=self.s.con.execute('SELECT path FROM evidence WHERE id=?',(eid,)).fetchone()[0]
                lines.append(f'- [原始证据 {eid[:10]}]({source})')
            lines.append('')
        if not shown:lines.append('暂无可展示的同设置对照或局部经验，不能宣称已掌握有效调优规律。')
        lines.extend(['','仅展示至多20条派生记录；完整原始证据和全部知识保留在本地数据库中。'])
        path=Path(path);tmp=path.with_suffix('.pending');tmp.write_text('\n'.join(lines),encoding='utf-8');tmp.replace(path)

    def report(self):
        state=self._state(); active=set(state['active']); facts=[]
        for row in self.s.con.execute('SELECT id,body FROM memory_facts'):
            if row['id'] in active: facts.append(json.loads(row['body']))
        return dict(status=state['status'],refreshed_at=state.get('refreshed_at'),
                    facts=sum(r['kind']=='FULL_RESULT' for r in facts),
                    comparisons=sum(r['kind']=='COMPARISON' for r in facts),
                    supported_local=sum(r['status']=='SUPPORTED_LOCAL' for r in facts),
                    scope='LOCAL_ONLY',submission_allowed=False,target_version='USER_DOUBLE_TWO_V1')
