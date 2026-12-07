"""Hash-verified bridge results for the existing SC -> PC delivery gate.

Read-only projection: this module neither migrates the research database nor
writes worker candidate files, simulation state, or submission state.
"""
import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from .bridge import fields_of, P
from .signal_feed import _excluded
from tools.jobkey import job_key

MAX_HANDOFFS=100
MAX_RESULTS=100
MAX_EVIDENCE_BYTES=4*1024*1024


def _finite(value):
    return type(value) in (int,float) and math.isfinite(value)


def _verified(root, row):
    path=Path(row['path']).resolve()
    if not path.is_relative_to(root) or path.suffix.lower()!='.json':return None
    if type(row['size']) is not int or not 0<row['size']<=MAX_EVIDENCE_BYTES:return None
    with path.open('rb') as f:raw=f.read(MAX_EVIDENCE_BYTES+1)
    if len(raw)!=row['size'] or hashlib.sha256(raw).hexdigest()!=row['digest']:return None
    value=json.loads(raw)
    return value if isinstance(value,dict) else None


def _valid_result(result, manifest):
    if not isinstance(result,dict):return False
    cases=manifest.get('new',[])+manifest.get('reused',[])
    matching=[c for c in cases if isinstance(c,dict) and c.get('expr')==result.get('expr') and c.get('jobkey')==result.get('jobkey') and c.get('role')==result.get('role')]
    if len(matching)!=1:return False
    settings=matching[0].get('settings') or manifest.get('settings')
    if not isinstance(settings,dict) or settings.get('simulationMode')!='FULL':return False
    if any(k not in settings or settings[k] is None for k in ('region','universe','delay','decay','neutralization','truncation','simulationMode')):return False
    if result.get('settings')!=settings or result.get('mode')!='FULL' or result.get('status') not in ('OK','REUSED'):return False
    if not isinstance(result.get('alpha'),str) or not result['alpha']:return False
    if not _finite(result.get('sharpe')) or not _finite(result.get('fitness')) or result['sharpe']<1.58 or result['fitness']<1:return False
    cases=manifest.get('new',[])+manifest.get('reused',[])
    matching=[c for c in cases if isinstance(c,dict) and c.get('expr')==result.get('expr') and c.get('jobkey')==result.get('jobkey') and c.get('role')==result.get('role')]
    if len(matching)!=1 or result.get('role') not in ('control','variant'):return False
    if job_key(result['expr'],settings)!=result['jobkey']:return False
    dataset=manifest.get('dataset');field=manifest.get('field');meta=matching[0].get('metadata_for_case') or manifest.get('metadata')
    if not isinstance(dataset,str) or not dataset or not isinstance(meta,dict):return False
    actual=fields_of(result['expr'])-P.SUPPORT_FIELDS
    if not 1<=len(actual)<=2 or field not in actual:return False
    for name in actual:
        m=meta.get(name)
        if not isinstance(m,dict) or m.get('id')!=name:return False
        ds=m.get('dataset');ds=ds.get('id') if isinstance(ds,dict) else ds
        if ds!=dataset:return False
    checks=result.get('checks')
    if not isinstance(checks,list) or any(not isinstance(c,dict) for c in checks):return False
    if any(c.get('result')=='FAIL' for c in checks) or result.get('fails'):return False
    for name in P.REQUIRED_CHECKS:
        values=[c.get('result') for c in checks if c.get('name')==name]
        if not values or any(v!='PASS' for v in values):return False
    return True


def candidates(root, plan):
    """Return alpha -> verified row from at most 100 recent completed handoffs.

    Entry means basic FULL gates passed; SC, PC and all existing delivery checks
    still belong to DeliveryWatcher. Missing or damaged proof fails closed.
    """
    root=Path(root).resolve();path=root/'30_runs/research_flow/flow.sqlite'
    if not isinstance(plan,str) or not re.fullmatch(r'[A-Za-z0-9_-]+',plan):raise ValueError('invalid plan name')
    if not path.is_file():return {}
    out={}
    try:
        excluded=_excluded(root)
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as con:
            con.row_factory=sqlite3.Row
            rows=con.execute('''SELECT h.id,h.task,h.manifest,f.evidence,f.created,e.path,e.digest,e.size
                FROM simulation_handoffs h JOIN bridge_feedback f ON f.handoff=h.id
                JOIN evidence e ON e.id=f.evidence
                WHERE h.target_plan=? AND h.state IN ('COMPLETED','REUSED')
                ORDER BY f.created DESC,h.id DESC LIMIT ?''',(plan,MAX_HANDOFFS)).fetchall()
            for row in rows:
                try:
                    manifest=json.loads(row['manifest'])
                    if not isinstance(manifest,dict) or manifest.get('task_id')!=row['task'] or manifest.get('target_plan')!=plan:continue
                    body=_verified(root,row)
                    if not body or body.get('handoff')!=row['id']:continue
                    results=body.get('results')
                    if not isinstance(results,list) or len(results)>MAX_RESULTS:continue
                    if not _finite(row['created']):continue
                    stamp=datetime.fromtimestamp(row['created'],timezone.utc).isoformat()
                    for result in results:
                        try:
                            if not _valid_result(result,manifest) or result['alpha'] in excluded:continue
                            aid=result['alpha']
                            if aid in out:continue
                            out[aid]=dict(result,settings=result['settings'],dataset=manifest['dataset'],field=manifest['field'],
                                family='research_bridge:'+str(row['task']),ts=stamp,source_evidence=row['evidence'])
                        except (ValueError,TypeError,KeyError,OverflowError):continue
                except (OSError,ValueError,TypeError,KeyError,OverflowError):continue
    except (sqlite3.Error,OSError,ValueError,TypeError):return {}
    return out
