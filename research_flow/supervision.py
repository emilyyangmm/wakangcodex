"""Durable cross-stage follow-up. Local evidence only; no model/API/worker writes."""
import json
from datetime import datetime
from pathlib import Path

LEASE=600
OWNERS={'BASIC':('delivery_watch','刷新基础检查；真实失败交定向调优'),
 'SC':('delivery_watch','按当前提交池补完整本地SC；超限交新机制研究'),
 'PC':('delivery_watch','在原检查预算内跟进正式PC；遵守限流与错误退避'),
 'VERIFY':('delivery_watch','补逐年及剩余门禁，缺项不得放行')}

def load(path):
 try:return json.loads(Path(path).read_text())
 except (OSError,ValueError):return {}

def save(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 tmp=path.with_suffix('.pending');tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False));tmp.replace(path)

def epoch(value):
 try:return datetime.fromisoformat(value).timestamp()
 except (TypeError,ValueError):return 0

def delivery_priorities(root,now):
 d=load(Path(root)/'30_runs/research_flow/supervision/latest.json')
 if not 0<=now-d.get('at',0)<LEASE or not d.get('delivery_fresh'):return []
 return d.get('delivery_priority',[])[:8]

def follow_up(root,status,now):
 root=Path(root);out=root/'30_runs/research_flow/supervision'
 old=load(out/'latest.json');issues={i['key']:dict(i) for i in old.get('issues',[])}
 delivery=load(root/'30_runs/delivery_watch/latest.json')
 fresh=bool(delivery and 0<=now-epoch(delivery.get('updated'))<LEASE)
 def track(key,stage,owner,action,evidence,timeout=1800,not_before=0):
  prior=issues.get(key,{})
  changed=not prior or prior.get('stage')!=stage or prior.get('resolved')
  progress=now if changed else prior.get('last_progress',now)
  deadline=max(progress+timeout,not_before if changed else prior.get('initial_not_before',0))
  issues[key]={'key':key,'stage':stage,'owner':owner,'next_action':action,
   'first_seen':prior.get('first_seen',now),'last_seen':now,'last_progress':progress,
   'deadline':deadline,'overdue':now>=deadline,'not_before':not_before,
   'initial_not_before':not_before if changed else prior.get('initial_not_before',0),
   'resolved':False,'evidence':evidence,'follow_up':'升级排障，继续推进其他无阻塞任务' if now>=deadline else '等待责任服务回执'}
 def close(key,reason):
  if key in issues:issues[key].update(resolved=True,resolved_at=now,resolution=reason,overdue=False)
 if not fresh:track('delivery:stale','STALE','delivery_watch','恢复本地报告更新；旧报告不能证明候选通过',{'updated':delivery.get('updated')},600)
 else:close('delivery:stale','本地交付报告恢复新鲜')
 health=status.get('model_health') or {}
 if status.get('state')=='WAIT_MODEL_BACKOFF':
  track('research:model',health.get('code') or issues.get('research:model',{}).get('stage','MODEL_BACKOFF'),
   'autopilot','到期有界探测模型；退避期间继续本地信号、反馈和检查跟进',health,1800,health.get('next_probe_at',0))
 elif health.get('last_success') and health['last_success']>=issues.get('research:model',{}).get('first_seen',now):close('research:model','模型已真实调用成功')
 priorities=[]
 if fresh:
  for c in delivery.get('all_assessed',delivery.get('candidates',[])):
   aid=c.get('alpha');stage=c.get('stage');key='candidate:'+str(aid)
   if not aid:continue
   if c.get('color')=='RED' or stage=='EXCLUDED':close(key,'原候选被排除，不代表研究成功');continue
   if c.get('ready') is True:close(key,'交付服务完整门禁核验通过');continue
   if stage not in OWNERS:continue
   owner,action=OWNERS[stage]
   needs_tuning=stage=='BASIC' and (c.get('quality') or {}).get('meets') is False
   if needs_tuning:owner,action='autopilot','低于用户指标底线；按已有信号与历史实验定向调优，先不请求SC/PC'
   recovery=load(root/'30_runs/delivery_watch/recovery.json').get('pc:'+aid,{}) if stage=='PC' else {}
   track(key,stage,owner,action,{'alpha':aid,'reasons':c.get('reasons',[]),'check_status':recovery.get('status'),
    'platform_result':recovery.get('platform_result'),'attempts':recovery.get('attempts',0),'evidence':recovery.get('evidence')},
    2700 if stage=='PC' else 1800,recovery.get('next_at',0))
   # Cooling checks remain visible, but must not monopolize scarce detail refreshes.
   if not needs_tuning and (stage!='PC' or recovery.get('next_at',0)<=now):
    priorities.append((0 if stage=='PC' and recovery.get('status')=='RUNNING' else 1 if stage=='PC' else 2,
     recovery.get('at',0) if stage=='PC' else issues[key]['last_progress'],aid))
  for h in delivery.get('health',[]):
   progress=load(root/('30_runs/smart_'+h['plan'])/'progress.json')
   supply_key='supply:'+h['plan']
   progress_fresh=0<=now-epoch(progress.get('updated'))<LEASE
   if progress_fresh and not progress.get('inflight_jobs') and progress.get('pending',0)>0 and progress.get('postable')==0 and progress.get('quota_left',0)>0:
    track(supply_key,'BLOCKED_QUEUE','worker_supply','恢复字段资格补充；检查dataset_supply具体错误与下次重试，禁止绕过theme门禁',
     {'pending':progress['pending'],'postable':0,'dataset_supply':progress.get('dataset_supply'),'free_supply':progress.get('free_supply')},300)
   elif progress_fresh and progress.get('inflight_jobs',0)>0:
    close(supply_key,'真实投递恢复；有效完成另计')
   key='worker:'+h['plan']
   if not h.get('watchdog_ok'):track(key,'STALE','worker_watchdog','检查既有守护与回执，不另开回测器',h,600)
   else:close(key,'守护心跳恢复；不代表实验有效')
   key='idle:'+h['plan']
   if h['plan']==status.get('target_plan') and not h.get('inflight_jobs') and not h.get('pending'):
    track(key,'EMPTY_QUEUE','autopilot','核对模型/审查/预算卡点，推进可执行研究源',{'research_state':status.get('state'),'model_code':health.get('code')},600)
   else:close(key,'队列或在途恢复；有效完成另计')
 for b in status.get('blocks',[]):
  track('task:'+str(b['task']),b['code'],'autopilot','按原退回原因有界纠偏；不绕过审查，经济否决不盲重试',b,1800,b.get('next_at',0))
 for handoff in status.get('handoffs',[]):
  if handoff.get('state') in ('COMPLETED','REUSED'):
   close('task:'+str(handoff['task']),'已有可核验交接结果；不代表指标通过')
 # Missing entries remain unresolved: disappearance and repeated HTTP attempts are not success.
 prior_counts=old.get('counters',{});counts={}
 for h in delivery.get('health',[]) if fresh else []:counts[h['plan']]=(h.get('experience') or {}).get('full_results',0)
 deltas={k:max(0,v-prior_counts[k]) for k,v in counts.items() if k in prior_counts}
 result={'at':now,'delivery_fresh':fresh,'delivery_priority':[a for _,_,a in sorted(priorities)][:8],
  'issues':list(issues.values()),'open_count':sum(not i['resolved'] for i in issues.values()),
  'overdue_count':sum(not i['resolved'] and i['overdue'] for i in issues.values()),
  'counters':counts or prior_counts,'new_full_results_since_previous_snapshot':deltas,
  'research_state':status.get('state'),'auto_submit':False,
  'escalations':[{'key':i['key'],'owner':i['owner'],'action':i['next_action'],'evidence':i['evidence']} for i in issues.values() if not i['resolved'] and i['overdue']]}
 save(out/'latest.json',result)
 lines=['# 总调度卡点跟进','',f'未解决 {result["open_count"]} 项；逾期 {result["overdue_count"]} 项。',
  '只以真实阶段推进或明确回执结案；重试、进程存活、研究调用结束均不算回测成功。','']
 for i in sorted(issues.values(),key=lambda i:(i['resolved'],not i['overdue'],i['first_seen'])):
  if i['resolved']:continue
  lines.append(f'- {i["key"]}：{i["stage"]}；负责 {i["owner"]}；'+('逾期需排障' if i['overdue'] else '跟进中')+f'；下一步：{i["next_action"]}')
 p=out/'latest.md';tmp=p.with_suffix('.pending');tmp.write_text('\n'.join(lines)+'\n');tmp.replace(p)
 return result
