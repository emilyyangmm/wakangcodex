"""Promote exact, measured local FULL signals to bounded independent research.

This feed never reads platform APIs, simulates, or edits the source history.
A family is a work grouping, not proof of statistical independence.
"""
import json
import re
import time
from datetime import datetime
from pathlib import Path
from .store import encode
from .knowledge import _snapshot
from .bridge import fields_of, P
from .normalization import auxiliary_group_dependencies
from tools.jobkey import job_key
from tools.signal_strength import assess, rank

_REQUIRED = ('region','universe','delay','decay','neutralization','truncation','simulationMode')


def _json(path):
    try:
        value=json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):
        return {}


def _excluded(root):
    rejected=set(_json(root/'30_runs/user_marks/rejections.json').get('items',{}))
    marks=_json(root/'30_runs/user_marks/state.json').get('items',{})
    cache=_json(root/'30_runs/delivery_watch/live_cache.json')
    for aid in set(marks)|set(cache):
        mark=marks.get(aid) or {};cached=cache.get(aid) or {}
        if cached.get('detail') and (not mark or cached.get('at',0)>mark.get('at',0)):
            color=cached['detail'].get('color')
        else:
            color=mark.get('color')
        if color=='RED':rejected.add(aid)
    return rejected


def _candidate(plan, job, result, source, excluded):
    settings=job.get('settings');case=job.get('case')
    if not isinstance(settings,dict) or not isinstance(case,dict):return None
    if any(k not in settings or settings[k] is None for k in _REQUIRED):return None
    if settings.get('region') not in ('USA','HKG') or (settings.get('region')=='HKG' and settings.get('universe') not in ('TOP800','TOP500')):return None
    if settings.get('region')=='USA' and settings.get('universe')!='TOP3000':return None
    if any(settings.get(k)!=v for k,v in [('delay',1),('simulationMode','FULL')]):return None
    if result.get('status')!='OK' or result.get('mode') not in (None,'FULL'):return None
    if result.get('alpha') in excluded:return None
    expr=case.get('expr');dataset=case.get('dataset') or job.get('dataset')
    if not isinstance(expr,str) or not expr.strip() or not isinstance(dataset,str) or not dataset.strip():return None
    if case.get('dataset') and job.get('dataset') and case['dataset']!=job['dataset']:return None
    if job.get('plan',plan)!=plan or result.get('plan',plan)!=plan:return None
    if any(job.get(k)!=result.get(k) or not job.get(k) for k in ('jobkey','job')):return None
    try:
        if job_key(expr,settings)!=job['jobkey']:return None
        fields=sorted(fields_of(expr)-P.SUPPORT_FIELDS-auxiliary_group_dependencies(expr))
    except (ValueError,TypeError):return None
    if not 1<=len(fields)<=2:return None
    metadata=case.get('metadata') or job.get('metadata') or {}
    if not isinstance(metadata,dict):return None
    for field in fields:
        m=metadata.get(field)
        if m is not None:
            if not isinstance(m,dict):return None
            ds=m.get('dataset');ds=ds.get('id') if isinstance(ds,dict) else ds
            if m.get('id')!=field or ds!=dataset:return None
        elif len(fields)==2:return None
    field=case.get('field') or job.get('field') or fields[0]
    if field not in fields:return None
    base=dict(result,expr=expr,settings=settings,mode='FULL')
    # Checks are preserved as observed; absent checks do not imply PASS.
    if 'checks' not in base:base['checks']=[]
    if not assess(base)['has_signal']:return None
    family=job.get('family') or case.get('family') or dataset+':'+field
    if not isinstance(family,str) or not family:return None
    return {'plan':plan,'dataset':dataset,'field':field,'settings':settings,'base':base,
            'metadata':metadata,'family':family,'ts':result.get('ts'),
            'source_job':job,'source_result':result,'source_result_location':source,
            'signal_scope':'family grouping only; not independent signal evidence'}


def _existing_families(store):
    """Keep task and measured-baseline identity, including native source tasks."""
    families={}
    for row in store.con.execute('SELECT * FROM tasks'):
        try:
            task=dict(row);payload=json.loads(task['payload']);record={}
            if payload.get('source_evidence'):
                evidence=store.con.execute('SELECT path FROM evidence WHERE id=?',(payload['source_evidence'],)).fetchone()
                if evidence:
                    raw=json.loads(Path(evidence['path']).read_text(encoding='utf-8'))
                    record=raw.get('record',raw)
            plan=payload.get('plan') or record.get('plan')
            family=payload.get('family') or record.get('family')
            if plan and family:
                task['payload']=payload;task['record']=record
                families.setdefault((plan,family),[]).append(task)
        except (ValueError,OSError,TypeError,KeyError):continue
    return families


def _measured_identity(record):
    base=record.get('base') or {};settings=base.get('settings') or record.get('settings') or {}
    try:
        if any(k not in settings or settings[k] is None for k in _REQUIRED):return None
        if base.get('status')!='OK' or not assess(dict(base,settings=settings))['has_signal']:return None
        key=job_key(base['expr'],settings)
        if base.get('jobkey') and base['jobkey']!=key:return None
        return key,settings,base
    except (ValueError,TypeError,KeyError):return None


def _lineage(task,plan):
    p=task['payload']
    return p.get('source_lineage') or p.get('bridge_target_plan',plan)+':'+task['direction']+':'+str(p.get('source_evidence') or task['id'])


def _settled(store, tid, tables, seen=None):
    """Research approval is not simulation completion; inspect actual handoffs.

    Feedback children may omit family identity, so follow bridge_feedback links
    explicitly rather than relying on the task's payload or family index.
    """
    seen=set() if seen is None else set(seen)
    if tid in seen:return False
    seen.add(tid)
    row=store.con.execute('SELECT state FROM tasks WHERE id=?',(tid,)).fetchone()
    if not row:return False
    handoffs=[]
    if 'simulation_handoffs' in tables:
        handoffs=store.con.execute('SELECT id,state FROM simulation_handoffs WHERE task=?',(tid,)).fetchall()
    if any(h['state'] not in ('COMPLETED','REUSED') for h in handoffs):return False
    if row['state']=='APPROVED':
        if not handoffs:return False
    elif row['state'] not in ('REJECTED','BLOCKED','COMPLETED','DONE'):
        return False
    if 'bridge_feedback' in tables:
        for handoff in handoffs:
            feedback=store.con.execute('SELECT task FROM bridge_feedback WHERE handoff=?',(handoff['id'],)).fetchone()
            if feedback and feedback['task'] is not None:
                child=feedback['task']
                if 'bridge_task_sources' in tables:
                    dispatched=store.con.execute('SELECT task FROM bridge_task_sources WHERE source=?',(child,)).fetchone()
                    if dispatched:child=dispatched['task']
                if not _settled(store,child,tables,seen):return False
    return True


def _undeclared_baseline(record):
    """A known unusable, unstarted source cannot veto another measured baseline.

    Unknown evidence is still blocking. Never infer that an extra field is same-library.
    """
    base=record.get('base') or {};field=record.get('field');dataset=record.get('dataset')
    if not field or not dataset or not base.get('expr'):return False
    try:actual=fields_of(base['expr'])-P.SUPPORT_FIELDS-auxiliary_group_dependencies(base['expr'])
    except (ValueError,TypeError):return False
    known={field}
    for f,m in (record.get('metadata') or {}).items():
        if not isinstance(m,dict):continue
        ds=m.get('dataset');ds=ds.get('id') if isinstance(ds,dict) else ds
        if m.get('id')==f and ds==dataset:known.add(f)
    return bool(actual-known)


def sync_signals(store, plans, max_new=8, now=None, lookback_hours=8):
    """Create at most max_new family tasks; improve only never-started QUEUED tasks.

    Returns counts (created, updated, retained, eligible_families). Requires the
    history tables populated by knowledge.sync. Only timestamped results from the
    last lookback_hours are admitted; old history remains available to Memory.
    Missing/unknown facts are omitted.
    """
    if type(max_new) is not int or max_new<0:raise ValueError('max_new must be a nonnegative integer')
    if isinstance(lookback_hours,bool) or not isinstance(lookback_hours,(float,int)) or not 0<lookback_hours<=168:raise ValueError('lookback_hours must be >0 and <=168')
    now=time.time() if now is None else now
    since=now-lookback_hours*3600
    plans=list(dict.fromkeys(plans))
    if any(not isinstance(p,str) or not re.fullmatch(r'[a-zA-Z0-9_-]+',p) for p in plans):raise ValueError('invalid plan name')
    counts={'created':0,'updated':0,'retained':0,'eligible_families':0}
    tables={r[0] for r in store.con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {'history_jobs','history_results'}<=tables:return counts
    excluded=_excluded(store.root);best={};existing=_existing_families(store)
    for plan in plans:
        jobs={}
        for row in store.con.execute('SELECT jobkey,job,body FROM history_jobs WHERE plan=?',(plan,)):
            try:jobs[(row['jobkey'],row['job'])]=json.loads(row['body'])
            except (ValueError,TypeError):continue
        for row in store.con.execute('SELECT body,source FROM history_results WHERE plan=?',(plan,)):
            try:
                result=json.loads(row['body'])
                if not isinstance(result,dict):continue
                try:
                    parsed=datetime.fromisoformat(result.get('ts') or '')
                    if parsed.tzinfo is None:continue
                    stamp=parsed.timestamp()
                    if not since<=stamp<=now:continue
                except (ValueError,TypeError,OverflowError):continue
                job=jobs.get((result.get('jobkey'),result.get('job')))
                if not isinstance(job,dict):continue
                from tools.anomaly_audit import attach
                result=attach(store.root,result)
                record=_candidate(plan,job,result,row['source'],excluded)
            except (ValueError,TypeError,KeyError):continue
            if record:
                key=(plan,record['family'])
                if key not in best or rank(record['base'])>rank(best[key]['base']):best[key]=record
    counts['eligible_families']=len(best)
    for (plan,family),record in sorted(best.items(),key=lambda item:(rank(item[1]['base']),item[0]),reverse=True):
        key=f'signal-feed:{plan}:{family}'
        family_tasks=existing.get((plan,family),[])
        family_tasks=[t for t in family_tasks if not (
            t['state']=='QUEUED' and not t['attempts'] and _undeclared_baseline(t['record'])
            and ('bridge_task_sources' not in tables or not store.con.execute('SELECT 1 FROM bridge_task_sources WHERE source=?',(t['id'],)).fetchone()))]
        old=None;predecessor=None
        if family_tasks:
            # Unknown evidence and active work block concurrent family research.
            identities=[_measured_identity(t['record']) for t in family_tasks]
            if any(identity is None for identity in identities):
                counts['retained']+=1;continue
            candidate=_measured_identity(record)
            if candidate is None:
                counts['retained']+=1;continue
            current_key,current_settings,current_base=candidate
            if any(any(identity[1].get(k)!=current_settings.get(k) for k in ('region','universe','delay','instrumentType','simulationMode')) or t['record'].get('dataset')!=record['dataset'] or t['record'].get('field')!=record['field'] for t,identity in zip(family_tasks,identities)):
                counts['retained']+=1;continue
            predecessor=max(family_tasks,key=lambda t:rank(t['record']['base']))
            if current_key in {identity[0] for identity in identities} or rank(current_base)<=rank(predecessor['record']['base']):
                counts['retained']+=1;continue
            blocked=False;updatable=[]
            for task in family_tasks:
                dispatched=None
                if 'bridge_task_sources' in tables:
                    dispatched=store.con.execute('SELECT task FROM bridge_task_sources WHERE source=?',(task['id'],)).fetchone()
                if dispatched:
                    if not _settled(store,dispatched[0],tables):blocked=True
                if task['state']=='QUEUED' and not task['attempts'] and not dispatched:
                    updatable.append(task)
                elif not dispatched and not _settled(store,task['id'],tables):
                    blocked=True
            if blocked or len(updatable)>1:
                counts['retained']+=1;continue
            if updatable:
                # Never relabel an unstarted old-settings proposal as a new control.
                if _measured_identity(updatable[0]['record'])[1]!=current_settings:
                    counts['retained']+=1;continue
                old=updatable[0]
            else:key+=':'+current_key
            # Preserve the original scheduler lineage and direction so rejected
            # review or a successor job cannot bypass existing cooldown policy.
            lineage=_lineage(old or predecessor,plan)
            direction=(old or predecessor)['direction']
            cooldown=store.con.execute('SELECT cool_until FROM directions WHERE key=?',(direction,)).fetchone()
            if cooldown and cooldown[0]>now:
                counts['retained']+=1;continue
            if 'source_review_health' in tables:
                cooldown=store.con.execute('SELECT max(cool_until) FROM source_review_health WHERE lineage=? OR direction=?',(lineage,direction)).fetchone()[0]
                if cooldown and cooldown>now:
                    counts['retained']+=1;continue
        else:
            st=record['settings'];lineage=None;direction=f"{st['region']}/{st['universe']}/{st['delay']}/"+record['dataset']+'/'+record['field']
        if not old and counts['created']>=max_new:continue
        if not old and store.con.execute('SELECT 1 FROM tasks WHERE key=?',(key,)).fetchone():
            counts['retained']+=1;continue
        eid=_snapshot(store,'history-signal:'+plan+':'+family,record)
        payload=dict(old['payload']) if old else {}
        payload.update({'plan':plan,'dataset':record['dataset'],'field':record['field'],'family':family,
                 'settings':record['settings'],'source_evidence':eid})
        payload.setdefault('goal','基于真实FULL最优基线独立研究，保留原式对照，最多4条单变量变体；同族不代表独立信号。')
        if lineage:payload['source_lineage']=lineage
        if predecessor and not old:payload['signal_predecessor']=predecessor['id']
        if old:
            with store.con:
                cur=store.con.execute("UPDATE tasks SET payload=? WHERE id=? AND state='QUEUED' AND attempts=0",(encode(payload),old['id']))
            counts['updated' if cur.rowcount else 'retained']+=1
        else:
            store.add_task(key,'depth',direction,payload)
            counts['created']+=1
    return counts
