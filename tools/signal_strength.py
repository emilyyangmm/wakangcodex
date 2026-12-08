"""Research signals are seeds, not deliveries. Keep the best measured incumbent."""
import math

def num(x):
 try:return float(x) if not isinstance(x,bool) and math.isfinite(float(x)) else None
 except (TypeError,ValueError,OverflowError):return None

def assess(row):
 row=row or {};sh,fit=num(row.get('sharpe')),num(row.get('fitness'))
 mode=row.get('mode') or (row.get('settings') or {}).get('simulationMode')
 finite=sh is not None and fit is not None
 from tools.anomaly_audit import classify
 artifact=classify(row)['state']!='CLEAR'
 counts=[num(row.get(k)) for k in ('long','short')]
 artifact=artifact or any(v is not None and v<100 for v in counts)
 valid=bool(row.get('alpha') and row.get('status') in ('OK','REUSED') and mode=='FULL' and finite and not artifact)
 strong=bool(valid and ((sh>=1.2 and fit>=.8) or (sh>=2.0 and fit>=.5)))
 gaps=[]
 if valid:
  if sh<2:gaps.append('USER_SHARPE_2')
  if fit<2:gaps.append('USER_FITNESS_2')
 return dict(has_signal=strong,user_gaps=gaps,needs_amplification=strong and bool(gaps),quality_reached=valid and not gaps,
             target={'sharpe':2.0,'fitness':2.0},gap_values={'sharpe':max(0,2-sh),'fitness':max(0,2-fit)} if finite else {},
             note='双2优选差距独立于平台FAIL；普通RA能否交付另按1.58/1.0及完整门禁判定。')

def rank(row):
 sh,fit=num((row or {}).get('sharpe')),num((row or {}).get('fitness'))
 if sh is None or fit is None:return (-float('inf'),)*4
 confirmed=(row or {}).get('fails') or []
 basic_fails=[x for x in confirmed if x not in ('SELF_CORRELATION','PROD_CORRELATION','POWER_POOL_CORRELATION') and not x.startswith(('DELIVERY_','USER_'))]
 return (-len(basic_fails),min(sh/2,fit/2),min(sh,2)+min(fit,2),fit)

def continuation(base,variants,generation,stagnant=0,max_generations=5):
 rows=[r for r in [base,*variants] if r and assess(r)['has_signal'] and (r is base or target_progress(base,r))]
 incumbent=max(rows,key=rank) if rows else base
 progress=bool(incumbent and base and target_progress(base,incumbent))
 n=0 if progress else stagnant+1
 return dict(incumbent=incumbent,quality_progress=progress,stagnant_rounds=n,switch_hypothesis=n>=2,
             **{'continue':bool(incumbent and assess(incumbent)['needs_amplification'] and generation<max_generations)})

def handoff_decision(row,decision):
 """Preserve a measured seed for AI research even if platform repair just closed it."""
 if not assess(row)['needs_amplification']:return decision
 out=dict(decision,handoff=True,quality_target={'sharpe':2.0,'fitness':2.0})
 out['reason']=str(decision.get('reason',''))+'；已有实测信号，交独立AI追求双2优选；普通RA交付另按1.58/1.0及完整门禁判定。'
 return out

def target_progress(base,variant):
 """Objective progress, not a claim that every metric rose or platform passed."""
 if any(num(r.get(k)) is None for r in (base,variant) for k in ('sharpe','fitness')):return False
 def known_failures(row):
  return {x for x in row.get('fails') or [] if isinstance(x,str) and x not in ('SELF_CORRELATION','PROD_CORRELATION','POWER_POOL_CORRELATION') and not x.startswith(('DELIVERY_','USER_'))}
 if known_failures(variant)-known_failures(base):return False
 return rank(variant)>rank(base)
