"""Free-only single-field rescue experiments; no submissions."""
import pathlib,json,requests,re,datetime,sys
R=pathlib.Path(__file__).resolve().parents[2];O=R/'tracking/overnight_tuning_20261201';O.mkdir(exist_ok=True);sys.path.insert(0,str(R/'tools'));import smart_policy as P
if (O/'queued.json').exists():raise SystemExit('Experiment already queued; no duplicate')
zero=set(json.loads((R/'foundation/free_fields_usa_top3000_d1.json').read_text())['zero_fields']);ops={x['name'] for x in json.loads((R/'tracking/continuous_theme_20261129/operators.json').read_text()) if 'REGULAR' in x.get('scope',[])}
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post('https://api.worldquantbrain.com/authentication',timeout=30).raise_for_status()
items=[('omPL6wNb','debt_to_equity_ratio_metric_36','VECTOR'),('O068EOZ7','earnings_surprise_frequency','MATRIX'),('O068aXdv','credit_default_risk_assessment_3','VECTOR')];direct=[]
for aid,f,typ in items:
 assert f in zero
 r=s.get('https://api.worldquantbrain.com/data-fields',params={'instrumentType':'EQUITY','region':'USA','universe':'TOP3000','delay':1,'search':f,'limit':50},timeout=35);r.raise_for_status();m=next(x for x in r.json().get('results',[]) if x['id']==f);assert m['type']==typ and m['dataset']['id']=='ai_equity_alpha' and m['category']['id']=='model';(O/(f+'_metadata.json')).write_text(json.dumps(m,indent=2))
 r=s.get('https://api.worldquantbrain.com/alphas/'+aid+'/recordsets/yearly-stats',timeout=35);(O/(aid+'_yearly.json')).write_text(json.dumps({'http':r.status_code,'data':r.json() if r.content.strip() and 'json' in r.headers.get('Content-Type','') else None},indent=2))
 a=json.loads((R/'tracking/overnight_review_20261201'/(aid+'.json')).read_text());x=f'vec_avg({f})' if typ=='VECTOR' else f;x=f'winsorize(ts_backfill({x},120),std=4)';pre='x='+x+'; '
 if aid=='omPL6wNb':
  cases=[('SUBINDUSTRY',pre+'group_rank(-ts_quantile(x,40),industry)','Simplify duplicated cross-sectional ranks and test finer risk neutralization.'),('INDUSTRY',pre+'group_zscore(-ts_av_diff(x,60),subindustry)','Relative leverage deviation without imposing Gaussian tails.'),('SUBINDUSTRY',pre+'group_rank(-ts_delta(x,20)/(1+abs(ts_delay(x,20))),industry)','Relative deleveraging rather than leverage level.'),('STATISTICAL',pre+'group_rank(-ts_decay_linear(ts_rank(x,60),5),subindustry)','Smooth single-field temporal rank to reduce noisy concentration.')]
 elif aid=='O068EOZ7':
  cases=[('SUBINDUSTRY',pre+'group_rank(ts_delta(x,60),industry)','Test changing surprise frequency rather than historically persistent high frequency.'),('STATISTICAL',pre+'group_zscore(ts_av_diff(x,40),industry)','Compare frequency against its recent baseline.')]
 else:
  cases=[('SUBINDUSTRY',pre+'group_rank(-ts_mean(x,20),industry)','Test low default-risk level instead of old own-history deviation.'),('STATISTICAL',pre+'group_rank(-ts_delta(x,60),industry)','Test sustained improvement in default risk.')]
 for neutral,e,hyp in cases:
  e=re.sub(r'\bx\b',lambda match:x,e[len(pre):])
  assert P.uses_only(e,zero);assert set(re.findall(r'\b([A-Za-z_]\w*)\s*\(',e))<=ops
  st={**a['settings'],'neutralization':neutral};d={'op':'inject','dataset':'ai_equity_alpha','field':f,'type':typ,'exprs':[e],'settings':st,'strong':aid=='omPL6wNb','note':'overnight_tuning_20261201 base='+aid+'; '+hyp+' Free-only, single field, not submission.','by':'Codex'};assert not P.validate_directive(d);direct.append(d)
(O/'plan.json').write_text(json.dumps(direct,ensure_ascii=False,indent=2))
with (R/'30_runs/smart_usa_d1_opt/ai/directives.jsonl').open('a') as h:
 for d in direct:h.write(json.dumps(d,ensure_ascii=False)+'\n')
(O/'queued.json').write_text(json.dumps({'time':datetime.datetime.now().astimezone().isoformat(),'count':len(direct),'directives':direct},indent=2));print('QUEUED',len(direct),'free-only focused experiments: debt4, surprise2, default-risk2',flush=True)
