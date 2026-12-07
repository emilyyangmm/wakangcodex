import json,pathlib,requests,time,re,sys,datetime
root=pathlib.Path('/Users/emily/Downloads/brain-lab');out=root/'tracking/continuous_theme_20261129';out.mkdir(exist_ok=True);b='https://api.worldquantbrain.com';kind=sys.argv[1];dest=out/kind;dest.mkdir(exist_ok=True)
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post(b+'/authentication',timeout=30).raise_for_status()
def read(url,**kwargs):
 for _ in range(12):
  r=s.get(url,**kwargs)
  if r.status_code!=429:return r
  wait=max(60,float(r.headers.get('Retry-After') or 60));print('READ_BACKOFF',kind,wait,flush=True);time.sleep(wait)
 raise RuntimeError('Read throttled; accepted simulation receipt remains preserved')
def base(src):return json.loads((out/(src+'_source.json')).read_text())
if kind=='credit01':
 a=base('d59AWkL2');f='winsorize(ts_backfill(vec_avg(lending_fee_bid_rate),120),std=4)';g='winsorize(ts_backfill(vec_avg(rate_bin_upper_limit_d1),120),std=4)'
 cases=[(f'group_rank(-ts_zscore({f},22),industry)','REVERSION_AND_MOMENTUM',4),(f'group_neutralize(ts_rank(-{f},60),industry)','CROWDING',4),(f'group_rank(-ts_av_diff({g},20),industry)','STATISTICAL',4),(f'group_neutralize(-ts_regression({g},ts_delay({g},1),60,rettype=0),industry)','REVERSION_AND_MOMENTUM',4)]
elif kind=='credit02':
 a=base('LL8PWRQ1');prepared=json.loads((out/'credit02_prepared.json').read_text());cases=[(x['regular'],x['settings']['neutralization'],x['settings']['decay']) for x in prepared]
elif kind.startswith(('analyst','cfmodel','fundamental')):
 a=base('LL8gp9r2');prepared=json.loads((out/(kind+'_prepared.json')).read_text());cases=[(x['regular'],x['settings']['neutralization'],x['settings']['decay']) for x in prepared]
elif (out/(kind+'_prepared.json')).exists():
 a=base('d59AWkL2' if kind.startswith('credit') else 'XgNlNjbx' if kind.startswith('option') else 'j2VzpqzQ' if kind.startswith('sentiment') else 'pwW1zYO3' if kind.startswith('valuation') else 'LL8gp9r2' if kind.startswith('debt') else 'ZYXo7VM1' if kind.startswith('shortflow') else 'GrQ8MVAP' if kind.startswith('probability') else '3q0ljqVQ' if kind.startswith('asi') else 'E5mXQrpG');prepared=json.loads((out/(kind+'_prepared.json')).read_text());cases=[(x['regular'],x['settings']['neutralization'],x['settings']['decay']) for x in prepared]
else:
 a=base('E5mXQrpG');f='winsorize(ts_backfill(mean_return_last_trade_price_interval,20),std=4)';g='winsorize(ts_backfill(mean_bid_vwap_ratio_60m_pre_close_2,20),std=4)'
 cases=[(f'group_neutralize(-ts_mean({f},3),industry)','STATISTICAL',16),(f'group_neutralize(-ts_decay_linear({f},5),subindustry)','STATISTICAL',12),(f'group_rank(ts_zscore({g},60),industry)','REVERSION_AND_MOMENTUM',8),(f'group_neutralize(ts_regression({g},ts_delay({g},1),60,rettype=0),industry)','STATISTICAL',8)]
ops=json.loads((out/'operators.json').read_text());valid={x['name'] for x in (ops if isinstance(ops,list) else ops['results'])}
payload=[]
for expr,n,d in cases:
 assert not (set(re.findall(r'\b(\w+)\s*\(',expr))-valid)
 st=dict(a['settings']);st.update(neutralization=n,decay=d);payload.append({'type':'REGULAR','settings':st,'regular':expr})
(dest/'plan.json').write_text(json.dumps(payload,indent=2));(dest/'expressions.txt').write_text('\n'.join(c['regular'] for c in payload))
import subprocess
from research_flow.operator_policy import inspect
guard_results=[inspect(c['regular'],18) for c in payload]
(dest/'guard.txt').write_text(json.dumps(guard_results,ensure_ascii=False,indent=2));assert all(r['passed'] for r in guard_results),guard_results
# Fresh field eligibility, exact match; no private account data saved.
fields=['lending_fee_bid_rate','rate_bin_upper_limit_d1'] if kind=='credit01' else ['rate_bin_upper_limit_d1','loaned_market_value_usd','new_loaned_share_count_d1','available_share_count','loan_utilization_ratio_d1'] if kind=='credit02' else ['mean_return_last_trade_price_interval','mean_bid_vwap_ratio_60m_pre_close_2']
if kind.startswith('intraday') and kind!='intraday01':fields+=['mean_trade_volume_30m_pre_close_2']
if kind.startswith('credit') and kind not in ('credit01','credit02'):fields=['lending_fee_bid_rate']
if kind.startswith('option'):fields=['opt40_ivcall1080','opt40_ivput1080']
if kind.startswith('book'):fields=['analyst_book_value_revision_ntm_1m']
if kind=='book02':fields=['analyst_book_value_diffusion_fy1_1m','analyst_book_value_diffusion_fy1_3m']
if kind.startswith('sentiment'):fields=['sentiment_weighting_method2']
if kind.startswith('valuation'):fields=['pe_ratio_trailing_4q','price_to_smartest_ratio_fy1_earnings']
if kind.startswith('micro'):fields=['mean_bid_vwap_ratio_30m_pre_close_2','mean_bid_vwap_ratio_60m_pre_close_2']
if kind.startswith('debt'):fields=['debt_coverage_ratio_metric2']
if kind.startswith('shortflow'):fields=['rsk59_shortinterestpct']
if kind.startswith('probability'):fields=['prob_label4_1day_5quantile','prob_label0_1day_5quantile','prob_label4_5day_5quantile','prob_label0_5day_5quantile']
if kind=='probability03':fields+=['prob_label4_10day_5quantile','prob_label0_10day_5quantile']
if kind.startswith('asi'):fields=['quantile_label_1bucket_5day_ohlcv_2']
if kind.startswith('analyst'):fields=['avg_surprise_net_income_fxadj']
if kind=='analyst_eps01':fields=['mean_surprise_value_fxadj_eps_annual12']
if kind=='analyst_revision01':fields=['mean_estimate_fxadj_eps_annual12_3','mean_estimate_four_weeks_prior_fxadj_eps_annual12_3','stddev_estimate_fxadj_eps_annual12_3','mean_estimate_three_months_prior_fxadj_eps_annual12_3']
if kind.startswith('cfmodel'):fields=['cashflow_stability_score']
if kind.startswith('fundamental'):fields=['operating_cash_flow','total_assets_reported']
if kind.startswith('debt_cf'):fields+=['cashflow_stability_score']
for field in fields:
 if (dest/(field+'_metadata.json')).exists():continue
 r=read(b+'/data-fields',params={'instrumentType':'EQUITY','region':a['settings']['region'],'universe':a['settings']['universe'],'delay':1,'search':field,'limit':50},timeout=35);r.raise_for_status();items=[x for x in r.json().get('results',[]) if x.get('id')==field];assert items,'Field not confirmed '+field;(dest/(field+'_metadata.json')).write_text(json.dumps(items,indent=2))
receipt=dest/'receipt.json'
pref=out/'research_preferences.json'
if pref.exists() and not (receipt.exists() and json.loads(receipt.read_text()).get('location')):
 policy=json.loads(pref.read_text());blocked_ds=set(policy.get('excluded_dataset_ids',[]));blocked_cat=set(policy.get('category_signal_exclusions',[]))
 for field in fields:
  for meta in json.loads((dest/(field+'_metadata.json')).read_text()):
   dataset=(meta.get('dataset') or {}).get('id');category=(meta.get('category') or {}).get('id')
   if meta.get('type')=='MATRIX' and any(re.search(r'\bvec_\w+\(\s*'+re.escape(field)+r'\s*\)',case['regular']) for case in payload):
    (dest/'validation_failure.json').write_text(json.dumps({'field':field,'type':'MATRIX','reason':'Vector aggregation cannot be applied directly to a matrix field'},indent=2));raise SystemExit('Expression field-type mismatch')
   if dataset in blocked_ds or category in blocked_cat:
    (dest/'policy_rejected.json').write_text(json.dumps({'field':field,'dataset':dataset,'category':category},indent=2));raise SystemExit('New simulation excluded by user category preference')
if receipt.exists():
 d=json.loads(receipt.read_text());assert d.get('location'),'Inspect previous receipt before any repost';loc=d['location']
else:
 r=s.post(b+'/simulations',json=payload,timeout=60);d={'http':r.status_code,'location':r.headers.get('Location'),'body':r.text,'time':datetime.datetime.now().astimezone().isoformat(),'retry_after':r.headers.get('Retry-After')};receipt.write_text(json.dumps(d,indent=2));print('POST',kind,d,flush=True)
 if r.status_code!=201:raise SystemExit
 loc=d['location'];assert loc
for _ in range(150):
 r=read(loc,timeout=40)
 if r.status_code==429:time.sleep(max(30,float(r.headers.get('Retry-After') or 30)));continue
 r.raise_for_status();d=r.json() if r.content.strip() else {}; (dest/'progress.json').write_text(json.dumps(d,indent=2))
 if d.get('status') in ('ERROR','FAIL','CANCELLED') and not d.get('children'):
  (dest/'errors.json').write_text(json.dumps(d,indent=2));(dest/'results.json').write_text('[]');print('ERROR',kind,d,flush=True);break
 if d.get('alpha') or (d.get('children') and not r.headers.get('Retry-After') and d.get('status') not in ('PENDING','RUNNING')):
  ids=[d['alpha']] if d.get('alpha') else [];errors=[];unresolved=False
  for child in d.get('children',[]):
   u=child if isinstance(child,str) else child['id'];u=u if u.startswith('http') else b+'/simulations/'+u;j=read(u,timeout=35).json()
   if j.get('alpha'):ids.append(j['alpha'])
   elif j.get('status') in ('ERROR','FAIL','CANCELLED'):errors.append(j)
   else:unresolved=True
  if errors:(dest/'errors.json').write_text(json.dumps(errors,indent=2));print('CHILD_ERRORS',kind,json.dumps(errors)[:1800],flush=True)
  if unresolved:time.sleep(12);continue
  results=[]
  for i in ids:
   r=read(b+'/alphas/'+i,timeout=35);r.raise_for_status();a=r.json();results.append(a);(dest/(i+'.json')).write_text(json.dumps(a,indent=2));m=a.get('is') or {};print('RESULT',kind,i,m.get('sharpe'),m.get('fitness'),m.get('turnover'),[(x['name'],x.get('value')) for x in m.get('checks',[]) if x['result']=='FAIL'],flush=True)
  (dest/'results.json').write_text(json.dumps(results,indent=2));break
 time.sleep(12)
