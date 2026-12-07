import pathlib,json,re,requests,datetime,sys,sqlite3
R=pathlib.Path(__file__).resolve().parents[2];O=R/'tracking/leverage_structures_legs_20261201';O.mkdir(exist_ok=True);sys.path.insert(0,str(R/'tools'));import smart_policy as P
if (O/'queued.json').exists():raise SystemExit('Already queued; preserve history')
a=json.loads((R/'tracking/overnight_review_20261201/omPL6wNb.json').read_text());base=a['regular']['code'];field='debt_to_equity_ratio_metric_36';zero=set(json.loads((R/'foundation/free_fields_usa_top3000_d1.json').read_text())['zero_fields']);allowed={o['name'] for o in json.loads((R/'tracking/continuous_theme_20261129/operators.json').read_text()) if 'REGULAR' in o.get('scope',[])}
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post('https://api.worldquantbrain.com/authentication',timeout=30).raise_for_status();meta={}
for f in [field,'gross_margin_score','earnings_quality_score_4']:
 assert f in zero
 r=s.get('https://api.worldquantbrain.com/data-fields',params={'instrumentType':'EQUITY','region':'USA','universe':'TOP3000','delay':1,'search':f,'limit':50},timeout=35);r.raise_for_status();m=next(x for x in r.json()['results'] if x['id']==f);assert m['dataset']['id']=='ai_equity_alpha';assert m['category']['id']=='model';meta[f]=m
(O/'metadata.json').write_text(json.dumps(meta,indent=2))
f='winsorize(ts_backfill(vec_avg('+field+'),120),std=4)'
def leg(name):
 raw='vec_avg('+name+')' if meta[name]['type']=='VECTOR' else name
 return 'group_rank(ts_backfill('+raw+',120),industry)'
g=leg('gross_margin_score');q=leg('earnings_quality_score_4')
cases=[('vol_normalized_change',f'group_rank(-ts_delta({f},5)/(0.0001+ts_std_dev(ts_delta({f},1),60)),industry)',[],'Use deleveraging relative to its own change volatility, reducing dominance of volatile names.'),('autoregressive_innovation',f'group_rank(-ts_regression({f},ts_delay({f},1),60,rettype=0),industry)',[],'Test leverage below its own lag-based expectation, rather than min-max or Gaussian reshaping.'),('compress_tails',f'group_neutralize(signed_power(group_rank(-ts_quantile({f},20),industry)-0.5,0.5),sector)',[],'Compress score tails to test breadth in sub-universe without a new data field.'),('margin_add_5pct',f'0.95*({base})+0.05*({g})',['gross_margin_score'],'Keep original score dominant with a small same-dataset margin-quality leg.'),('quality_add_5pct',f'0.95*({base})+0.05*({q})',['earnings_quality_score_4'],'Keep original score dominant with a small same-dataset earnings-quality leg.'),('quality_confirm_10pct',f'({base})*(0.95+0.1*({q}))',['earnings_quality_score_4'],'Quality controls position confidence, rather than replacing deleveraging signal.')]
# Deduplicate against local experiments by expression + effective settings.
existing=set()
for n in ['usa_d1_ra','usa_d1_opt']:
 p=R/('30_runs/wave_sm_'+n+'/jobs.jsonl')
 for line in p.open():
  j=json.loads(line);existing.add((re.sub(r'\s+','',j.get('case',{}).get('expr','')),json.dumps(j.get('settings',{}),sort_keys=True)))
direct=[]
for name,e,extra,hyp in cases:
 assert P.uses_only(e,zero),e;assert set(re.findall(r'\b([A-Za-z_]\w*)\s*\(',e))<=allowed
 if (re.sub(r'\s+','',e),json.dumps(a['settings'],sort_keys=True)) in existing:continue
 d={'op':'inject','dataset':'ai_equity_alpha','field':field,'type':'VECTOR','exprs':[e],'extra_fields':extra,'settings':a['settings'],'strong':True,'note':'leverage_structures_legs_20261201 '+name+'; '+hyp+' Free-only, same-dataset, no submission.','by':'Codex'};assert not P.validate_directive(d);direct.append(d)
(O/'plan.json').write_text(json.dumps(direct,ensure_ascii=False,indent=2))
with (R/'30_runs/smart_usa_d1_opt/ai/directives.jsonl').open('a') as h:
 for d in direct:h.write(json.dumps(d,ensure_ascii=False)+'\n')
(O/'queued.json').write_text(json.dumps({'time':datetime.datetime.now().astimezone().isoformat(),'count':len(direct)},indent=2));print('QUEUED',len(direct),'free-only experiments: 3 different operator structures + 3 same-dataset small legs',flush=True)
