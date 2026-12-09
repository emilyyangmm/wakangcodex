"""Bottleneck-specific research decisions; never a submission authorization."""
import math
from tools.signal_strength import assess,rank,target_progress
BASIC=frozenset(('LOW_SHARPE','LOW_FITNESS','LOW_TURNOVER','HIGH_TURNOVER','CONCENTRATED_WEIGHT','LOW_SUB_UNIVERSE_SHARPE'))
CORRELATION=frozenset(('SELF_CORRELATION','PROD_CORRELATION','POWER_POOL_CORRELATION'))
def number(value):
 return type(value) in (int,float) and math.isfinite(value)
def checks(row):
 return {x['name']:x for x in row.get('checks') or [] if isinstance(x,dict) and isinstance(x.get('name'),str)}
def failures(row):
 return {k for k,v in checks(row).items() if v.get('result')=='FAIL'}|{x for x in row.get('fails') or [] if isinstance(x,str)}
def route(row,local_sc=None,platform_pc=None):
 cs=checks(row);fails=failures(row);sh=row.get('sharpe');fit=row.get('fitness')
 valid=number(sh) and number(fit)
 basic_pass=valid and sh>=1.58 and fit>=1 and BASIC<=cs.keys() and all(cs[n].get('result')=='PASS' for n in BASIC) and not (fails-CORRELATION)
 stage='WAIT_BASIC';reason='基础检查缺失或未完成，不视为通过。'
 if 'PROD_CORRELATION' in fails or (platform_pc or {}).get('platform_result')=='FAIL':stage='RETIRE_ORIGINAL';reason='PC已确认不通过，退出该原候选，不封禁字段。'
 elif not valid:reason='缺少有限数值FULL指标。'
 elif sh<1.58 or fit<1:stage='REPAIR_METRICS';reason='先修普通RA指标短板；双2仍是优选。'
 elif fails-CORRELATION:stage='REPAIR_BASIC';reason='先修基础失败项，再核相关性。'
 elif basic_pass:
  if not local_sc or not number(local_sc.get('value')):stage='WAIT_SC';reason='基础全过，等待绑定当前提交池的完整本地SC。'
  elif local_sc['value']>.7:stage='REPAIR_SC';reason='完整本地SC超限；只以新候选实测SC下降评价该方向。'
  elif not (cs.get('PROD_CORRELATION',{}).get('result')=='PASS' or platform_pc and number(platform_pc.get('value')) and (platform_pc['value']<=.7 or platform_pc.get('platform_result')=='PASS')):stage='WAIT_PC';reason='本地SC已过，等待平台PC，不据未知PC调参。'
  elif sh<2 or fit<2:stage='AMPLIFY_QUALITY';reason='普通指标及已测SC/PC通过，继续有界追求双2；原候选保留，其他提交门禁仍单独核验。'
  else:stage='FINAL_REVIEW';reason='进入完整交付复核；本模块不授予可提交状态。'
 # Legacy records lacking checks may still support bounded quality research, never delivery.
 research=stage in ('REPAIR_METRICS','REPAIR_BASIC','REPAIR_SC','AMPLIFY_QUALITY') or stage=='WAIT_BASIC' and valid and (sh<2 or fit<2)
 return dict(stage=stage,reason=reason,basic_pass=basic_pass,research_allowed=research,preferred=valid and sh>=2 and fit>=2,can_submit=False)
def experiment(base,variants,sc=None,pc=None):
 sc=sc or {};pc=pc or {};decision=route(base,sc.get(base.get('alpha')),pc.get(base.get('alpha')));stage=decision['stage'];incumbent=base;observations=[];waiting=False
 for v in variants:
  ds=v['sharpe']-base['sharpe'];df=v['fitness']-base['fitness'];dt=(v.get('turnover') or 0)-(base.get('turnover') or 0)
  newfails=(failures(v)-CORRELATION)-(failures(base)-CORRELATION)
  outcome='UNCHANGED_SUMMARY' if abs(ds)<1e-9 and abs(df)<1e-9 and abs(dt)<1e-9 else 'DEGRADED' if ds<0 or df<0 else 'MIXED_OR_SMALL_GAIN'
  progress=False
  if stage=='REPAIR_SC':
   vp=route(v,sc.get(v.get('alpha')))
   if vp['basic_pass'] and not newfails:
    if v.get('alpha') not in sc:outcome='WAIT_SC_MEASUREMENT';waiting=True
    elif sc[v['alpha']]['value'] < sc[incumbent['alpha']]['value']-.001:
     incumbent=v;progress=True;outcome='SC_PROGRESS'
  elif not newfails and target_progress(base,v):
   if rank(v)>rank(incumbent):incumbent=v
   outcome='TARGET_PROGRESS';progress=True
  if newfails:outcome='NEW_BASIC_FAILURE'
  observations.append(dict(alpha=v.get('alpha'),outcome=outcome,delta=dict(sharpe=ds,fitness=df,turnover=dt),new_basic_fails=sorted(newfails),settings_change={k:{'before':base.get('settings',{}).get(k),'after':value} for k,value in v.get('settings',{}).items() if base.get('settings',{}).get(k)!=value},expr_changed=v.get('expr')!=base.get('expr')))
 progress=incumbent is not base
 next_stage='WAIT_VARIANT_SC' if waiting and not progress else route(incumbent,sc.get(incumbent.get('alpha')),pc.get(incumbent.get('alpha')))['stage']
 return dict(sc_measurements={aid:{k:data.get(k) for k in ('value','at','region','pool_fingerprint','expected')} for aid,data in sc.items()},version='bottleneck-v2',route=decision,incumbent=incumbent,progress=progress,next_stage=next_stage,observations=observations,
             research_allowed=decision['research_allowed'] and next_stage!='WAIT_VARIANT_SC',
             parameter_experiments=sum(bool(x['settings_change']) for x in observations),
             limit='显示精度下不变不等于PnL相同；单次改善非经济因果；未知SC/PC不是失败。')
def goal(decision,stagnant=0):
 stage=decision['next_stage'];text='当前阶段 '+stage+'。'+decision['route']['reason']
 if stage=='REPAIR_SC':text+=' 保留基本门槛，针对已提交近邻区分风险暴露与独立信息结构；新变体基础全过后测完整本地SC，不以Fit升高冒充降相关。'
 elif stage=='AMPLIFY_QUALITY':text+=' 保留当前最好原式及真实设置对照，按双2差距选择少量有依据的表达式或单设置实验；不以换手抬高或SC/PC未复核的新变体冒充更好、更可提交。'
 elif stage in ('REPAIR_METRICS','REPAIR_BASIC','WAIT_BASIC'):text+=' 定位具体短板，优先保住已有优势；基础未确认全过不得声称可交。'
 text+=' 必须说明本轮为何选择或暂不选择股票池/中性化/衰减等设置，结合已测历史说明收益、代价、否定条件；少量单变量FULL，禁止网格穷举。'
 if stagnant>=2:text+=' 已连续两轮无目标改善，须换信息提取结构或验证有依据且未测过的同式单设置，禁止重复无效装饰；可轮转其他字段，不判字段无信号。'
 return text

def validate_parameter_decision(proposal):
 decision=proposal.get('parameter_decision')
 if not isinstance(decision,dict) or decision.get('choice') not in ('TRY_SINGLE_SETTING','DEFER_WITH_EVIDENCE'):
  raise ValueError('parameter_decision must explicitly choose a setting experiment or explain deferral')
 if any(not isinstance(decision.get(k),str) or not decision[k].strip() for k in ('reason','expected_effect','falsification')):
  raise ValueError('parameter decision requires evidence-based reason, tradeoff and falsification')
 variants=(proposal.get('proposal') or {}).get('variants') or []
 actual=any(bool(v.get('settings')) for v in variants if isinstance(v,dict))
 if actual!=(decision['choice']=='TRY_SINGLE_SETTING'):raise ValueError('parameter decision differs from actual variant settings')
 return decision

def task_goal(payload,base,local_sc,legacy_goal,platform_pc=None):
 """The selector must not overwrite a verified v2 bottleneck with legacy classification."""
 if not payload.get('purposeful_tuning_v2'):return legacy_goal
 current=route(base,local_sc,platform_pc)
 result=goal({'next_stage':current['stage'],'route':current},int(payload.get('stagnant_rounds',0)))
 return result+' 颜色是用户的优先提示，不覆盖本轮完整证据确定的阶段；历史与当前SC池按时间和指纹分别表述。'
