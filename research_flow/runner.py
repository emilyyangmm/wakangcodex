"""Shadow orchestration: prepares work; does not pretend to run an LLM."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from .knowledge import Knowledge, sync, build_packet
from .store import encode


def next_packet(s,owner,role=None,task_id=None,max_tokens=8000):
    # Roll back the claim if context validation fails. Build first against a
    # queued candidate inside the same write transaction as the eventual claim.
    # claim() owns its transaction, so preflight all eligible packets before it.
    import time
    now=time.time()
    if s.paused():return None
    rows=s.con.execute('''SELECT t.id FROM tasks t JOIN directions d ON d.key=t.direction JOIN cohorts c ON c.key=t.cohort
        WHERE (t.state='QUEUED' OR (t.state='RUNNING' AND t.lease<=? AND t.attempts<3))
        AND d.cool_until<=? AND (? IS NULL OR t.role=?) AND (? IS NULL OR t.id=?) ORDER BY c.last_claim,d.last_claim,t.id''',
        (now,now,role,role,task_id,task_id)).fetchall()
    if not rows:return None
    k=Knowledge(s.root)
    # Validate candidate first; concurrent claims can change selection, so use
    # an independent transaction below to undo only our own failed claim.
    usable=False
    for row in rows:
        try:
            build_packet(s,k,row[0],max_tokens=max_tokens);usable=True;break
        except (ValueError,OSError) as exc:
            with s.con:
                s.con.execute("UPDATE tasks SET state='BLOCKED' WHERE id=? AND state='QUEUED'",(row[0],))
                s.event(row[0],'packet_blocked',{'reason':str(exc)})
    if not usable:return None
    task=s.claim(owner,role=role,task_id=task_id)
    if not task:return None
    try:
        return build_packet(s,k,task['id'],max_tokens=max_tokens)
    except (ValueError,OSError) as exc:
        with s.con:
            s.con.execute("UPDATE tasks SET state='BLOCKED',owner=NULL,lease=NULL,claim_token=NULL WHERE id=? AND owner=? AND state='RUNNING'",
                          (task['id'],owner))
            s.event(task['id'],'packet_failed',{'reason':str(exc)})
        raise


def write_report(s,day=None):
    day=day or datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    # Date validation prevents output-path traversal.
    datetime.strptime(day,'%Y-%m-%d')
    stats=s.stats()
    from .forum import Forum
    from .templates import Templates
    forum=Forum(s).info()
    templates=Templates(s).list()
    connected=stats['model']=='LIVE_ROUND_VERIFIED'
    text='\n'.join([
        '# 本地研究流程简报 · '+day,
        '', ('模式：已接通Codex独立研究与审查，研究提议不触发模拟。' if connected else '模式：只读影子运行。尚未接入真实模型，不代表已自主研究或模拟。'),
        '现有回测器、暂停状态、槽位和配额均不由本流程修改。',
        '', '## 任务与证据', '',
        '```json', encode(stats), '```', '',
        '## 需要处理的事项', '',
        ('- Codex研究与独立审查已有真实成功回合；不会自动新增模拟。' if connected else '- 模型配置尚未核验：BLOCKED_MODEL_CONFIG；未产生模型费用。'),
        '- 若有隔离记录，查看 quarantine；缺证据与失败分开记录。',
        '- APPROVED 仅是本地研究审查通过，不是可提交判定；不会写回测指令。',
        '', '## 模板与论坛', '',
        '本地论坛帖子：'+str(forum['posts'])+'；已提取候选表达式：'+str(forum['templates'])+'；实时连接：'+forum['live_status']+'。',
        '本地研究模板版本：'+str(len(templates))+'；换字段/窗口不计为结构创新。',
        '论坛结构匹配的提议先进入FORUM_REVIEW_PENDING，不能直接推广；相似算子只提示人工或独立Agent复核。',
        '', '## 遍历说明', '',
        '目录行数按地区计，不等于独立字段数；已导入历史完成数不等于今日完成数。',
        '当前覆盖统计按实验键记录；结构族尚未分类时标为unknown_shape，不推断全库已遍历。',
        '默认按最近领取方向轮转；连续两轮有效对照无改善后，该结构路线冷却24小时。',
    ])+'\n'
    bridge_path=s.root/'30_runs/research_flow/bridge_config.json'
    if bridge_path.exists():
        import json
        bridge=json.loads(bridge_path.read_text())
        if bridge.get('enabled') is True:
            text=text.replace('研究提议不触发模拟。','研究Agent只读，预检和独立执行复核通过后由桥接器交既有回测队列。').replace('不会自动新增模拟。','可由独立桥接器追加经核验的有界模拟。').replace('不会写回测指令。','只有独立执行桥接器可写回测指令。')
            text+='\n## 已启用执行交接\n\n研究和审查Agent保持只读；独立桥接器核验后可追加现有 '+str(bridge.get('target_plan'))+' 的真实FULL模拟队列。研究APPROVED不等于执行通过，执行和回执见 [自动交接状态](autopilot/latest.md)。不自动提交。\n'
    last=s.con.execute("SELECT value FROM config WHERE key='last_round'").fetchone()
    if last:
        import json
        info=json.loads(last[0]);task=s.task(info['task_id'])
        text+='\n## 最近实际研究\n\n任务 '+str(task['id'])+'：'+task['state']+'。\n\n'+str((task['result'] or {}).get('summary',''))+'\n\n本轮模拟请求：0；研究方案仍待验证。\n'
    out=s.root/'30_runs/research_flow'
    (out/'reports').mkdir(parents=True,exist_ok=True)
    (out/'reports'/f'{day}.md').write_text(text,encoding='utf-8')
    (out/'latest.md').write_text(text,encoding='utf-8')
    return str(out/'latest.md')


def tick(s,plans):
    imported=sync(s,plans)
    report=write_report(s)
    return dict(s.stats(),imported=imported,report=report)
