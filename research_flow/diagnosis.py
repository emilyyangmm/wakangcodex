"""Evidence-bounded diagnosis before expression construction, never a platform verdict."""
from .sources import classify
from .store import encode
AXES=('MECHANISM','FIELD_SELECTION','TEMPORAL','GROUPING','MISSINGNESS','SCALING','PARAMETER','UNIVERSE','NEUTRALIZATION','DECAY','TRUNCATION','NAN_HANDLING','PASTEURIZATION','MAX_TRADE','MAX_POSITION')

def facts(record):
 info=classify(record);record=record if isinstance(record,dict) else {};base=record.get('base') or {}
 if not isinstance(base,dict):base={}
 failures=info['fails'];allowed=list(failures) if failures else ['EXPLORATION']
 user_quality=info['user_quality']
 if user_quality['user_gaps']:allowed=list(dict.fromkeys([*failures,*user_quality['user_gaps']]))
 elif not failures and (info['pending'] or info['correlation_fails']):allowed.append('WAIT_CORRELATION')
 details=[]
 for check in base.get('checks',[]) if isinstance(base.get('checks'),list) else []:
  if isinstance(check,dict) and check.get('result')=='FAIL' and check.get('name') in failures:
   details.append({k:check.get(k) for k in ('name','result','value','limit')})
 return {'version':'diagnosis-v1','source_class':info['kind'],'baseline':{k:base.get(k) for k in ('alpha','expr','mode','status','sharpe','fitness','turnover')},
         'user_quality':user_quality,'confirmed_failures':failures,'failure_details':details,'correlation_failures':info['correlation_fails'],'pending':info['pending'],
         'allowed_issues':allowed,'reverse_review_required':isinstance(base.get('sharpe'),(int,float)) and base['sharpe'] < -1.0,
         'limits':'只认当前baseline alpha原始失败项；没有具体阈值不推测差距。SC/PC缺失不是超限。测得信号不等于机制已证实。'}

def validate(plan,source):
 if not isinstance(plan,dict) or plan.get('primary_issue') not in source['allowed_issues']:raise ValueError('diagnosis primary issue lacks exact source evidence')
 axes=plan.get('axes')
 if not isinstance(axes,list) or not 1<=len(axes)<=3:raise ValueError('diagnosis needs one to three bounded axes')
 for a in axes:
  if not isinstance(a,dict) or a.get('axis') not in AXES or any(not isinstance(a.get(k),str) or not a[k].strip() for k in ('reason','falsification')):raise ValueError('diagnosis axis needs rationale and falsification')
 if len({a['axis'] for a in axes})!=len(axes):raise ValueError('diagnosis axes must differ')
 if not plan.get('known_limits'):raise ValueError('diagnosis must retain unknowns')
 if len(encode(plan).encode())>5000:raise ValueError('diagnosis exceeds bounded handoff')
 return plan

def validate_variants(variants,plan,require_switch=False,baseline=None,baseline_settings=None):
 if not variants:raise ValueError('diagnosed research requires executable variants')
 axes={a['axis'] for a in plan['axes']}
 if any(not isinstance(v,dict) or v.get('repair_axis') not in axes for v in variants):raise ValueError('each variant must reference a diagnosed repair axis')
 if len(variants)>1 and len({v['repair_axis'] for v in variants})<2:
  raise ValueError('batch repeats one repair direction; choose distinct diagnosed axes')
 if baseline_settings is not None:
  from .tuning_context import changes
  from .settings_catalog import TUNABLE
  mapping=dict(universe='UNIVERSE',neutralization='NEUTRALIZATION',decay='DECAY',truncation='TRUNCATION',nanHandling='NAN_HANDLING',pasteurization='PASTEURIZATION',maxTrade='MAX_TRADE',maxPosition='MAX_POSITION')
  for v in variants:
   if not v.get('settings'):continue
   diff=changes(baseline_settings,{**baseline_settings,**v['settings']})
   if len(diff)!=1 or not set(diff)<=TUNABLE:raise ValueError('parameter experiment requires one actual setting change')
   if v['repair_axis']!=mapping[next(iter(diff))]:raise ValueError('repair axis does not match actual setting change')
 if require_switch:
  from .templates import structural_key
  from .normalization import expression_fields
  if not baseline:raise ValueError('switching hypothesis requires original measured baseline')
  shape=structural_key(baseline,expression_fields(baseline)['data_fields'])
  # The actual expression must change, regardless of the valid diagnosed label.
  # TEMPORAL can introduce update information; the reviewer judges its merit.
  profile_probe=baseline_settings is not None and any(v.get('settings') and v.get('expr')==baseline for v in variants)
  if not profile_probe and not any(structural_key(v.get('expr',''),expression_fields(v.get('expr',''))['data_fields'])!=shape for v in variants):raise ValueError('stagnant hypothesis requires a changed information structure or a real single-setting experiment, not only a window')

def bounded_input(data,max_bytes=32000):
 import json
 value=json.loads(encode(data));removed=0
 while len(encode(value).encode())>max_bytes and value.get('experience_memory'):
  value['experience_memory'].pop();removed+=1;value['optional_context_omitted']=removed
 if len(encode(value).encode())>max_bytes and value.get('learning_context'):
  value['learning_context']={};value['optional_coverage_omitted']=True
 text=encode(value)
 if len(text.encode())>max_bytes:raise ValueError('diagnosis essential context exceeds budget; rules retained')
 return text

def bind_axes(variants,plan):
 """Bind omitted metadata only when diagnosis has one possible axis; review still verifies semantics."""
 import copy
 compiled=copy.deepcopy(variants);axes={a['axis'] for a in plan.get('axes',[])};proof=[]
 for index,v in enumerate(compiled,1):
  if not isinstance(v,dict):raise ValueError('structured variant required for axis binding')
  if v.get('repair_axis') in (None,''):
   if len(axes)!=1:raise ValueError('missing repair axis is ambiguous; cannot infer')
   axis=next(iter(axes));v['repair_axis']=axis
   proof.append(dict(variant_index=index,repair_axis=axis,basis='ONLY_DIAGNOSED_AXIS',semantic_change_verified=False))
  elif v['repair_axis'] not in axes:raise ValueError('explicit repair axis conflicts with diagnosis')
 return compiled,proof
