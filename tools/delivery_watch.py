"""Read-only, fail-closed delivery reports and local desktop notifications.
Never starts simulations or submits an Alpha. Optional bounded GET-only recovery reads PC/yearly.
"""
from __future__ import annotations
import argparse,fcntl,hashlib,json,math,os,subprocess,sys,time
from datetime import datetime
from pathlib import Path
import smart_policy as P
import local_corr as LC
import delivery_quality as Q
_PROJECT_ROOT=Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:sys.path.insert(0,str(_PROJECT_ROOT))
from research_flow.delivery_feed import candidates as bridge_candidates
from research_flow.supervision import delivery_priorities

MAX_AGE=6*3600

def stamp(now):return datetime.fromtimestamp(now).astimezone().isoformat(timespec='seconds')
def epoch(value):
 try:return datetime.fromisoformat(value).timestamp()
 except (ValueError,TypeError):return 0

def number(value):
 try:
  value=float(value)
  return value if math.isfinite(value) else None
 except (TypeError,ValueError):return None

def load(path,default=None):
 try:return json.loads(Path(path).read_text())
 except FileNotFoundError:return default

def save(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 pending=path.with_name(path.name+'.pending')
 pending.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False));pending.replace(path)

def rows(path):
 if not path.exists():return []
 out=[]
 for line in path.read_text().splitlines():
  try:out.append(json.loads(line))
  except ValueError:continue # writer may be appending its final line
 return out

def assess(row,state,live,now,audit_root=None):
 aid=row.get('alpha');checks=state.get('checks',{});reasons=[]
 def item(kind):return checks.get(f'{kind}:{aid}') or {}
 def value(kind):return item(kind).get('value') if item(kind).get('done') else None
 detail=value('detail') or {};detail=dict(detail)
 if str(detail.get('mode','')).upper()!='FULL':reasons.append('缺少完整 FULL 详情')
 for kind in ('detail','sc_local','pc','yearly'):
  age=now-epoch(item(kind).get('finished'))
  if age<0 or age>MAX_AGE:reasons.append(kind+' 检查过期或缺时间')
 sc=number(value('sc_local'));pc=number(value('pc'))
 local=item('sc_local').get('local') or {}
 if sc is None or sc>P.SC_OK:reasons.append('本地 SC 未通过')
 if not local or local.get('unfetched')!=0 or not isinstance(local.get('compared'),int):reasons.append('本地 SC 样本不完整')
 if pc is None:reasons.append('平台 PC 返回 ERROR，未取得有效读数' if item('pc').get('platform_result')=='ERROR' else '平台 PC 未出结果')
 # Fresh current detail is mandatory for the user RED mark and changed settings.
 if live is None:reasons.append('待刷新平台详情和 RED 标记')
 else:
  if live.get('color')=='RED':reasons.append('用户已标红')
  if live.get('status') not in ('UNSUBMITTED',):reasons.append('非未提交候选或状态未知')
  actual=live.get('settings') or {}
  expected=row.get('settings') or {}
  for k in set(expected)|set(actual):
   if k in ('visualization','simulationMode','language'):continue
   if actual.get(k)!=expected.get(k):reasons.append('平台设置与候选不一致');break
  if (live.get('regular') or {}).get('code')!=row.get('expr'):reasons.append('平台表达式与候选不一致')
  metrics=live.get('is') or {}
  for k in ('sharpe','fitness','turnover'):detail[k]=metrics.get(k)
  for k,v in [('long','longCount'),('short','shortCount')]:detail[k]=metrics.get(v)
  detail['margin_bp']=None if number(metrics.get('margin')) is None else number(metrics['margin'])*10000
  detail['checks']={c['name']:[c.get('result'),c.get('value'),c.get('limit')] for c in (live.get('is') or {}).get('checks',[]) if c.get('name')}
 from tools.anomaly_audit import attach
 if audit_root is not None:detail=attach(audit_root,dict(detail,alpha=aid,expr=row.get('expr'),settings=row.get('settings') or {}))
 quality=Q.evaluate(detail)
 reasons.extend(quality['reasons'])
 present=detail.get('checks') or {}
 for name in P.REQUIRED_CHECKS:
  if (present.get(name) or [None])[0]!='PASS':reasons.append(name+' 未明确 PASS')
 for name,v in present.items():
  if v and v[0]=='FAIL':reasons.append(name+' FAIL')
 try:verdict=P.final_verdict(detail,pc,sc,value('yearly'))
 except (TypeError,ValueError,KeyError):verdict={'status':'PENDING','fails':[],'pending':['详情不完整']}
 if verdict.get('status')!='READY':reasons.extend(verdict.get('fails',[])+verdict.get('pending',[]))
 return {'alpha':aid,'ready':not reasons,'reasons':sorted(set(reasons)),'verdict':verdict,'quality':quality,'color':live.get('color') if live else None,'tuning_focus':('TURNOVER_15_30' if live and live.get('color')=='PURPLE' else 'METRICS' if live and live.get('color')=='BLUE' else None),'candidate':row,'metrics':{k:detail.get(k) for k in ('sharpe','fitness','turnover','margin_bp')},'pc':pc,'sc':sc}

def mac_notify(title,message):
 # Pass data as argv, never interpolate code or invoke a shell.
 script='on run argv\n display notification (item 2 of argv) with title (item 1 of argv)\nend run'
 try:
  p=subprocess.run(['/usr/bin/osascript','-e',script,title,message],capture_output=True,text=True,timeout=12)
  return p.returncode==0
 except (OSError,subprocess.TimeoutExpired):return False

def notify_once(path,key,title,message,sender,now):
 data=load(path,{}) or {};old=data.get(key,{})
 if old.get('sent') or now-old.get('attempt_at',0)<1800:return False
 ok=bool(sender(title,message));data[key]={'sent':ok,'attempt_at':now,'at':stamp(now)};save(path,data)
 return ok

def summarize_results(root,plan,base,now):
 """Deterministic local experience, bound to actual receipts, without invented lessons."""
 source=root/f'30_runs/wave_sm_{plan}/results.jsonl'
 records=rows(source)
 valid=[r for r in records if r.get('mode')=='FULL' and r.get('status') in ('OK','REUSED') and r.get('alpha')]
 recent=valid[-10:]
 if not recent:return None
 evidence=[{k:r.get(k) for k in ('job','alpha','mode','status','sharpe','fitness','turnover','expr','settings')} for r in recent]
 digest=hashlib.sha256(json.dumps(evidence,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
 target=base/'experience'/f'{plan}-{digest[:20]}.json'
 if not target.exists():save(target,{'recorded':stamp(now),'source':str(source),'scope':plan,'kind':'OBSERVED_FULL_RESULTS','evidence_sha256':digest,'results':evidence,'limit':'真实回测回执汇总；未证明可提交、原创或收益，不扩大为整个数据集结论'})
 return {'full_results':len(valid),'latest_evidence':str(target),'recent':[{k:r.get(k) for k in ('job','alpha','sharpe','fitness','turnover')} for r in recent]}

def tick(root,plans,live_fetch=None,sender=mac_notify,now=None,sc_refresh=None,sc_pool=None,sc_cached=None,recovery=None):
 realtime=now is None
 root=Path(root);now=time.time() if realtime else now
 def observed_now():return time.time() if realtime else now
 if recovery is not None:recovery.begin()
 base=root/'30_runs/delivery_watch';base.mkdir(parents=True,exist_ok=True)
 rejected=(load(root/'30_runs/user_marks/rejections.json',{}) or {}).get('items',{})
 found=[];health=[];requests=0;budget=3;cache=load(base/'live_cache.json',{}) or {}
 # Read all state before overwriting any report; invalid state preserves last report.
 states={p:load(root/f'30_runs/smart_{p}/state.json',{}) for p in plans}
 submitted=load(root/'30_runs/_submitted_meta.json',{}) or {}
 sc_attempts=load(base/'sc_schedule.json',{}) or {};current_pool=None
 if sc_refresh is not None and sc_pool is not None:
  try:current_pool=sc_pool()
  except Exception:current_pool=None
 from sc_refresh import pool_fingerprint
 def bound_sc(data,region):
  expected=len(LC.same_region(current_pool or {},region))
  return bool(current_pool is not None and data and data.get('status')=='DONE' and data.get('pool_fingerprint')==pool_fingerprint(current_pool,region) and 0<=observed_now()-data.get('at',0)<MAX_AGE and number(data.get('value')) is not None and data.get('expected')==expected and expected>0 and (data.get('local') or {}).get('compared')==expected and (data.get('local') or {}).get('unfetched')==0 and (data.get('local') or {}).get('uncomparable',0)==0)
 for plan,state in states.items():
  run=root/f'30_runs/smart_{plan}'
  if not state:raise ValueError('missing state: '+plan)
  hb=load(run/'watchdog_heartbeat.json',{}) or {}
  age=observed_now()-(hb.get('ts') or 0)
  health.append({'plan':plan,'pending':len(state.get('pending',[])),'inflight_jobs':len(state.get('inflight',{})),'watchdog_age_seconds':round(age),'watchdog_ok':-60<=age<600,'inflight_batches':len(state.get('batches',{}))})
  health[-1]['simulation_slots_used']=sum(b.get('phase') in ('sending','poll') for b in state.get('batches',{}).values())+sum(not r.get('batch') and not r.get('child') and r.get('phase') in ('sending','poll') for r in state.get('inflight',{}).values())
  health[-1]['experience']=summarize_results(root,plan,base,now)
  candidates={r.get('alpha'):r for r in rows(run/'candidates.jsonl') if r.get('alpha')}
  completed_research=bridge_candidates(root,plan)
  for aid,row in completed_research.items():candidates.setdefault(aid,row)
  marked={}
  if plan=='usa_d1_opt':
   marked=load(root/'30_runs/user_marks/state.json',{}) or {}
   for aid,item in marked.get('items',{}).items():
    detail=item.get('detail') or {};settings=detail.get('settings') or {}
    if item.get('color') not in ('BLUE','PURPLE') or settings.get('region')!='USA' or settings.get('simulationMode')!='FULL':continue
    code=(detail.get('regular') or {}).get('code')
    if not code:continue
    candidates.setdefault(aid,{'alpha':aid,'expr':code,'settings':settings,'family':'user-mark:'+aid,'dataset':'人工标记','field':None,'ts':stamp(item['at'])})
    if item['at']>cache.get(aid,{}).get('at',0):cache[aid]={'at':item['at'],'detail':detail}

  candidates={aid:row for aid,row in candidates.items() if aid not in rejected}
  # Detail fetching and SC scheduling have independent fairness clocks.
  plan_requests=0;recalculate=[]
  priority=delivery_priorities(root,now)
  # Supervisor changes order only. Every identity, basic, SC and retry gate below still applies.
  rank={aid:i for i,aid in enumerate(priority)}
  ordered=sorted(candidates.items(),key=lambda pair:(rank.get(pair[0],len(rank)),cache.get(pair[0],{}).get('at',0),-epoch(pair[1].get('ts'))))
  # Reserve one request for oldest unseen evidence and one for a completed local-SC candidate.
  stale=[(a,r) for a,r in ordered if not 0<=now-cache.get(a,{}).get('at',0)<300]
  marked_stale=[(a,r) for a,r in stale if a in marked.get('items',{}) and marked['items'][a].get('color') in ('BLUE','PURPLE')]
  bridge_stale=[(a,r) for a,r in stale if a in completed_research]
  active_checks={key.split(':',1)[1] for key,item in (recovery.data.items() if recovery is not None else []) if key.startswith('pc:') and item.get('protocol')=='submission-check-v1' and item.get('status')=='RUNNING' and not item.get('done')}
  active_stale=[(a,r) for a,r in stale if a in active_checks]
  supervised_stale=[(a,r) for a,r in stale if a in rank]
  first=(active_stale or supervised_stale or bridge_stale or marked_stale or stale)
  refresh_ids={first[0][0]} if first else set()
  if sc_cached is not None:
   for a,r in stale:
    candidate_sc=sc_cached(a,(r.get('settings') or {}).get('region'))
    if a not in refresh_ids and bound_sc(candidate_sc,(r.get('settings') or {}).get('region')) and candidate_sc['value']<=P.SC_OK:
     refresh_ids.add(a);break
  for a,r in stale:
   if len(refresh_ids)>=2:break
   refresh_ids.add(a)
  for aid,row in ordered:
   check_keys=['detail','sc_local','pc','yearly']
   effective={'checks':{k+':'+aid:state.get('checks',{}).get(k+':'+aid,{}) for k in check_keys}}
   region=(row.get('settings') or {}).get('region')
   old_sc=effective['checks']['sc_local:'+aid]
   new_submission=any(epoch(m.get('submitted'))>epoch(old_sc.get('finished')) for m in submitted.get('alphas',{}).values() if isinstance(m,dict) and m.get('region')==region)
   prior=cache.get(aid,{})
   live=prior.get('detail') if 0<=now-prior.get('at',0)<300 else None
   if live is None and live_fetch is not None and aid in refresh_ids and plan_requests<2:
    plan_requests+=1;requests+=1
    try:
     live=live_fetch(aid);cache[aid]={'at':now,'detail':live}
    except Exception as exc:cache[aid]={'at':now,'error_type':type(exc).__name__}
   cached_sc=sc_cached(aid,region) if sc_cached is not None else None
   binding_ok=bound_sc(cached_sc,region) if sc_refresh is not None else not new_submission
   if sc_refresh is not None:
    # Worker values are never a fallback for a missing/current-pool-bound result.
    effective['checks']['sc_local:'+aid]={'done':False,'value':None}
    if binding_ok:effective['checks']['sc_local:'+aid]={'done':True,'finished':cached_sc['finished'],'value':cached_sc['value'],'local':cached_sc['local']}
   basic_ok=None
   if live is not None:
    detail=dict((effective['checks'].get('detail:'+aid) or {}).get('value') or {})
    detail.update(mode=(live.get('settings') or {}).get('simulationMode'),code=(live.get('regular') or {}).get('code'),settings=live.get('settings') or {})
    metrics=live.get('is') or {}
    for k in ('sharpe','fitness','turnover'):
     detail[k]=metrics.get(k)
    for k,v in [('long','longCount'),('short','shortCount')]:
     if v in metrics:detail[k]=metrics[v]
    if 'margin' in metrics:detail['margin_bp']=None if number(metrics['margin']) is None else number(metrics['margin'])*10000
    detail['checks']={c['name']:[c.get('result'),c.get('value'),c.get('limit')] for c in metrics.get('checks',[]) if c.get('name')}
    effective['checks']['detail:'+aid]={'done':True,'finished':stamp(now),'value':detail}
    basic_ok=(Q.evaluate(detail)['meets'] and detail.get('mode')=='FULL' and all((detail['checks'].get(k) or [None])[0]=='PASS' for k in P.REQUIRED_CHECKS) and not any(v[0]=='FAIL' for v in detail['checks'].values()) and live.get('color')!='RED' and live.get('status')=='UNSUBMITTED')
    identity=assess(row,effective,live,now,audit_root=root)
    basic_ok=basic_ok and not any(x in identity['reasons'] for x in ('平台设置与候选不一致','平台表达式与候选不一致'))
   if basic_ok is True and binding_ok and number(value_sc:=effective['checks']['sc_local:'+aid].get('value')) is not None and value_sc<=P.SC_OK and recovery is not None:
    for kind in ('pc','yearly'):
     old=effective['checks'][kind+':'+aid]
     missing=(number(old.get('value')) is None) if kind=='pc' else not old.get('value')
     if not old.get('done') or missing or now-epoch(old.get('finished'))>MAX_AGE:
      effective['checks'][kind+':'+aid]=recovery.check(kind,aid)
     recovered=effective['checks'][kind+':'+aid]
     if kind=='pc' and recovered.get('done') and recovered.get('protocol')=='submission-check-v1' and recovered.get('alpha')==aid and recovered.get('checks'):
      merged={c['name']:c for c in (live.get('is') or {}).get('checks',[]) if isinstance(c,dict) and c.get('name')}
      merged.update({c['name']:c for c in recovered['checks'] if isinstance(c,dict) and c.get('name')})
      live=dict(live);live['is']=dict(live.get('is') or {},checks=list(merged.values()))
      cache[aid]={'at':now,'detail':live,'checks_source':recovered.get('evidence')}

     if kind=='pc' and (number(effective['checks'][kind+':'+aid].get('value')) is not None and number(effective['checks'][kind+':'+aid].get('value'))>P.PC_OK):break
     # Yearly evidence can be collected while PC is pending; it does not waive PC.
   probe=assess(row,effective,live,now,audit_root=root);probe['plan']=plan
   probe['stage']=('EXCLUDED' if live and (live.get('color')=='RED' or live.get('status')!='UNSUBMITTED') else 'BASIC' if basic_ok is not True else 'SC' if not binding_ok or probe['sc'] is None or probe['sc']>P.SC_OK else 'PC' if probe['pc'] is None else 'VERIFY' if not probe['ready'] else 'READY')
   if sc_refresh is not None and not binding_ok:
    probe['ready']=False
    if basic_ok is True:
     probe['reasons'].append('本地 SC 自动重算排队中')
     if current_pool is not None and (not cached_sc or cached_sc.get('pool_fingerprint')!=pool_fingerprint(current_pool,region) or cached_sc.get('next_at',0)<=now):
      recalculate.append((sc_attempts.get(aid,0),len(found),aid,row,live,effective,region))
    elif basic_ok is None:probe['reasons'].append('等待基础指标复核，通过后自动重算本地 SC')
   elif sc_refresh is None and new_submission:
    probe['ready']=False;probe['reasons'].append('已提交池变化，等待本地 SC 重算')
   if binding_ok and sc_refresh is not None:probe['sc_refreshed']=True;probe['sc_source']='cache'
   found.append(probe)
  if recalculate:
   _,index,aid,row,live,effective,region=min(recalculate,key=lambda x:(x[0],x[2]))
   sc_attempts[aid]=now
   try:
    refreshed=sc_refresh(aid,region)
    if bound_sc(refreshed,region):
     effective['checks']['sc_local:'+aid]={'done':True,'finished':refreshed['finished'],'value':refreshed['value'],'local':refreshed['local']}
     probe=assess(row,effective,live,now,audit_root=root);probe.update(plan=plan,sc_refreshed=True,sc_source=refreshed.get('source','calculated'),stage='SC' if probe['sc'] is None or probe['sc']>P.SC_OK else 'PC' if probe['pc'] is None else 'VERIFY');found[index]=probe
    else:found[index]['reasons'].append('本地 SC 自动重算：'+str((refreshed or {}).get('status','WAIT_DATA'))+'（缺数据不放行）')
   except Exception as exc:found[index]['reasons'].append('本地 SC 重算暂未完成：'+type(exc).__name__)
 all_assessed=found
 research_pool=[r for r in all_assessed if r.get('color')!='RED' and (not r['quality']['meets'] or r.get('color') in ('BLUE','PURPLE'))]
 found=[r for r in all_assessed if r['quality']['meets']]
 ready=[r for r in found if r['ready']]
 # Every individually verified alpha is visible; never duplicate the same id.
 winners={}
 for r in ready:
  c=r['candidate'];key=r['alpha']
  if key not in winners or (r.get('pc') or 0)<(winners[key].get('pc') or 0):winners[key]=r
 ready=sorted(winners.values(),key=lambda r:(not r['quality']['preferred'],r.get('pc') or 0,r['alpha']))
 preferred=[r for r in ready if r['quality']['preferred']]
 standard=[r for r in ready if not r['quality']['preferred']]
 report={'updated':stamp(now),'ready':ready,'preferred':preferred,'standard':standard,'pending_count':len(found)-len(ready),'health':health,'live_requests':requests,'auto_submit':False,'candidates':found,'all_assessed':all_assessed,'research_pool':research_pool}
 autopilot=load(root/'30_runs/research_flow/autopilot/latest.json',{}) or {}
 report['research_bridge']={k:autopilot.get(k) for k in ('state','at','research_task','research_result')}
 report['local_sc_updates']=[{'alpha':r['alpha'],'sc':r.get('sc'),'plan':r['plan']} for r in found if r.get('sc_refreshed')]
 save(base/'research_pool.json',{'updated':stamp(now),'research_pool':research_pool})
 save(base/'sc_schedule.json',sc_attempts);save(base/'live_cache.json',cache);save(base/'latest.json',report)
 lines=['# 自动候选清单','',f'更新：{stamp(now)}','',f'核验通过：{len(ready)} 条；历史候选待核或未通过：{report["pending_count"]} 条。','普通 RA：Sharpe ≥ 1.58、Fitness ≥ 1.0 起筛；双2优选：Sharpe ≥ 2、Fitness ≥ 2。以下可提交项均须完成完整门禁，只有指标达线的不算。','正式提交由你操作；PC 未出、本地 SC 不完整或过期，均不会列入可提交清单。','']
 for h in health:lines.append(f'- {h["plan"]}：模拟占槽 {h["simulation_slots_used"]}，在途回执/任务 {h["inflight_jobs"]}，批次 {h["inflight_batches"]}，排队 {h["pending"]}；守护'+('正常' if h['watchdog_ok'] else '需要检查'))
 if autopilot:lines+=['',f'AI 研究交接状态：{autopilot.get("state")}；[查看研究与入队记录](../30_runs/research_flow/autopilot/latest.md)。']
 lines+=['','[查看总调度卡点跟进](../30_runs/research_flow/supervision/latest.md)']
 if report['local_sc_updates']:
  lines+=['','本地 SC 有效结果（含缓存）：'+ '；'.join(f'{r["alpha"]} = {r["sc"]:.4f}' for r in report['local_sc_updates'])+'。']
 lines+=['','## 双2优选（已完成核验）',f'共 {len(preferred)} 条。'+(' '+ '、'.join(r['alpha'] for r in preferred) if preferred else ''),'','## 可提交候选详情',f'共 {len(ready)} 条，其中普通档 {len(standard)} 条、双2优选 {len(preferred)} 条。提交一条后，其余候选须按新提交池重算本地SC。']
 for r in ready:
  c=r['candidate'];lines+=['',f'### {r["alpha"]} · '+('双2优选' if r['quality']['preferred'] else '普通可提交'),f'- 数据集：{c.get("dataset")}；字段：{c.get("field")}',f'- 指标：{json.dumps(r["metrics"],ensure_ascii=False)}',f'- 本地 SC：{r["sc"]}；平台 PC：{r["pc"]}',f'- 平台：[查看候选](https://platform.worldquantbrain.com/alpha/{r["alpha"]})','```',c.get('expr') or '', '```','设置：','```json',json.dumps(c.get('settings'),ensure_ascii=False,indent=2),'```']
 if not ready:lines+=['','目前没有满足完整核验条件的新候选。']
 lines+=['','## 待核原因（最多显示20条）','']
 for r in found[:20]:lines.append(f'- {r["alpha"]}：'+ '；'.join(r['reasons'])+(f'；本地 SC 已计算 {r["sc"]:.4f}' if r.get('sc_refreshed') else ''))
 marked=load(root/'30_runs/user_marks/state.json',{}) or {}
 preferred_watch={r['alpha']:{'alpha':r['alpha'],'metrics':r['metrics'],'status':r.get('stage'),'ready':r['ready'],'observed_at':stamp(now)} for r in all_assessed if r['quality']['preferred'] and r.get('color')!='RED' and r['alpha'] not in rejected and not r.get('verdict',{}).get('fails')}
 for aid,item in marked.get('items',{}).items():
  metrics=(item.get('detail') or {}).get('is') or {}
  if aid in rejected or item.get('color') not in ('BLUE','PURPLE') or not Q.evaluate(metrics)['preferred']:continue
  if any(c.get('result')=='FAIL' for c in metrics.get('checks',[]) if isinstance(c,dict)):continue
  preferred_watch.setdefault(aid,{'alpha':aid,'metrics':{k:metrics.get(k) for k in ('sharpe','fitness','turnover')},'status':'待刷新完整门禁','ready':False,'observed_at':stamp(item['at'])})
 report['excluded_by_user']=rejected
 report['preferred_watchlist']=list(preferred_watch.values());save(base/'latest.json',report)
 lines+=['','## 双2指标优选池（含待核，不能等同可提交）','']
 for r in preferred_watch.values():
  lines.append(f"- [{r['alpha']}](https://platform.worldquantbrain.com/alpha/{r['alpha']})："+json.dumps(r['metrics'],ensure_ascii=False)+f"；核验阶段：{r['status']}；指标观测：{r['observed_at']}")
 if not preferred_watch:lines.append('暂无符合当前筛选条件的双2优选候选。')
 lines+=['','## 已确认不通过的原候选','']
 for aid,item in rejected.items():lines.append(f"- {aid}：{item['reason']}；PC：{item.get('pc') if item.get('pc') is not None else '数值待核'}。不封禁整个字段。")
 path=root/'50_delivery/自动候选清单.md';path.parent.mkdir(exist_ok=True)
 tmp=path.with_suffix('.pending');tmp.write_text('\n'.join(lines)+'\n');tmp.replace(path)
 research_lines=['# 待调优研究池','','研究视图，可与可提交清单重叠；蓝色调指标、紫色调换手，红色原候选不重试。','普通RA初筛1.58/1.0；双2为优选。紫色换手调优目标15%至30%，不当作所有RA的通用硬门禁。',f'更新：{stamp(now)}；共 {len(research_pool)} 条。','']
 for r in research_pool:
  research_lines.append(f'- {r["alpha"]}：'+json.dumps(r['metrics'],ensure_ascii=False)+'；颜色：'+str(r.get('color'))+'；调优：'+str(r.get('tuning_focus'))+'；'+'；'.join(r['quality']['reasons']))
 research_path=path.with_name('待调优研究池.md');tmp=research_path.with_suffix('.pending');tmp.write_text('\n'.join(research_lines)+'\n');tmp.replace(research_path)
 marked=load(root/'30_runs/user_marks/state.json',{}) or {}
 mark_lines=['# 人工标记调优池','','红色原候选退出；蓝色调指标；紫色调换手至15%–30%。颜色不是具体PC读数，不自动提交。','']
 for aid,item in marked.get('items',{}).items():
  if aid in rejected or item.get('color') not in ('BLUE','PURPLE'):continue
  metrics=(item.get('detail') or {}).get('is') or {}
  mark_lines.append(f"- [{aid}](https://platform.worldquantbrain.com/alpha/{aid}) · {item['color']} · Sharpe {metrics.get('sharpe')} / Fitness {metrics.get('fitness')} / 换手 {metrics.get('turnover')} · 调优入队状态：{item.get('research_admission','待匹配原式')}；仅指标不代表可提交。")
 mark_path=path.with_name('人工标记调优池.md');mark_tmp=mark_path.with_suffix('.pending');mark_tmp.write_text('\n'.join(mark_lines)+'\n');mark_tmp.replace(mark_path)
 for r in ready:
  notify_once(base/'notifications.json','ready:'+r['alpha'],'BRAIN 有新候选待查看',f'{r["alpha"]} 已通过核验，请查看 brain-lab/50_delivery/自动候选清单。',sender,now)
 for h in health:
  if not h['watchdog_ok']:notify_once(base/'notifications.json','watchdog:'+h['plan']+':'+str(int(now//3600)),'BRAIN 后台需要检查',f'{h["plan"]} 守护心跳超过10分钟未更新。',sender,now)
 bridge_config=load(root/'30_runs/research_flow/bridge_config.json',{}) or {}
 if bridge_config.get('enabled') is True and autopilot and now-(autopilot.get('at') or 0)>1800:
  notify_once(base/'notifications.json','research-stale:'+str(int(now//3600)),'BRAIN 研究调度需要检查','AI 研究交接超过30分钟没有更新；现有回测由原守护继续运行。',sender,now)
 save(base/'heartbeat.json',{'at':now,'updated':stamp(now),'ready_count':len(ready),'plans':plans})
 return report

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--plans',nargs='+',default=['usa_d1_opt']);p.add_argument('--watch',action='store_true');p.add_argument('--interval',type=int,default=60);p.add_argument('--test-notification',action='store_true');a=p.parse_args()
 if a.test_notification:
  ok=mac_notify('BRAIN 提醒测试','这是自动提醒链路测试，不代表已有合格因子。');print(json.dumps({'notification_command_accepted':ok}));return 0 if ok else 1
 if a.interval<30:raise SystemExit('interval must be >=30')
 out=a.root/'30_runs/delivery_watch';out.mkdir(parents=True,exist_ok=True)
 with (out/'process.lock').open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:raise SystemExit('delivery watcher already running')
  client=None
  def get_client():
   nonlocal client
   if client is None:
    sys.path.insert(0,str(a.root/'lib'));from brain_client import BrainClient
    client=BrainClient();client.login()
   return client
  def fetch(aid):
   response=get_client().get('https://api.worldquantbrain.com/alphas/'+aid,retries=0)
   response.raise_for_status();return response.json()
  from sc_refresh import LocalSCRefresh
  sc_service=LocalSCRefresh(a.root,get_client)
  from check_recovery import CheckRecovery
  recovery=CheckRecovery(a.root,lambda url:get_client().get(url,retries=0),time.time)
  while True:
   try:
    result=tick(a.root,a.plans,fetch,sc_refresh=sc_service.calculate,sc_pool=sc_service.pool,sc_cached=sc_service.cached,recovery=recovery)
    print(json.dumps({'updated':result['updated'],'ready':len(result['ready']),'pending':result['pending_count']},ensure_ascii=False),flush=True)
   except Exception as exc:
    save(out/'error.json',{'at':stamp(time.time()),'error_type':type(exc).__name__})
    print('delivery scan failed: '+type(exc).__name__,flush=True)
    if not a.watch:return 1
   if not a.watch:return 0
   time.sleep(a.interval)
if __name__=='__main__':raise SystemExit(main())
