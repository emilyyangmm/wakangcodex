import pathlib,json,requests,re,datetime,sys
R=pathlib.Path(__file__).resolve().parents[2];O=R/'tracking/credit_pc_legs_20261130';O.mkdir(exist_ok=True);sys.path.insert(0,str(R/'tools'));import smart_policy as P
if (O/'queued.json').exists():raise SystemExit('Already queued; do not duplicate')
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post('https://api.worldquantbrain.com/authentication',timeout=30).raise_for_status()
fields=['debt_coverage_ratio_metric2','cashflow_stability_score','cashflow_trend_analysis_17','profit_margin_stability_score'];meta={}
for f in fields:
 r=s.get('https://api.worldquantbrain.com/data-fields',params={'instrumentType':'EQUITY','region':'USA','universe':'TOP3000','delay':1,'search':f,'limit':50},timeout=40);r.raise_for_status();m=next(x for x in r.json().get('results',[]) if x['id']==f);assert m['dataset']['id']=='ai_equity_alpha' and m['category']['id'] not in ['other','pv'];meta[f]=m
(O/'metadata.json').write_text(json.dumps(meta,indent=2))
a=next(x for x in json.loads((R/'tracking/continuous_theme_20261129/debt_cf01/results.json').read_text()) if x['id']=='KPVbPvbN');original=a['regular']['code'];prefix=original[:original.rfind(';')+1];core=original[original.rfind(';')+1:].strip();assert 'power(' in core
legs=[('cashflow_trend_analysis_17','group_zscore(ts_av_diff(ts_backfill(vec_avg(cashflow_trend_analysis_17),120),60),subindustry)'),('profit_margin_stability_score','group_zscore(ts_rank(ts_backfill(vec_avg(profit_margin_stability_score),120),120),subindustry)')];cases=[]
for field,h in legs:
 cases.append({'name':field+'_add15','expr':prefix+' a='+core+'; h='+h+'; group_neutralize(group_zscore(a,subindustry)+0.15*h,exchange)','extra':field,'hypothesis':'Small same-dataset complementary financial-quality leg; original signal remains dominant.'})
 cases.append({'name':field+'_confirm20','expr':prefix+' h='+h+'; group_neutralize(('+core+')*(0.8+0.2*rank(h)),exchange)','extra':field,'hypothesis':'Quality confirmation reweights the original signal without independently changing its sign.'})
allowed={x['name'] for x in json.loads((R/'tracking/continuous_theme_20261129/operators.json').read_text()) if 'REGULAR' in x.get('scope',[])}
for case in cases:
 assert set(re.findall(r'\b([A-Za-z_]\w*)\s*\(',case['expr']))<=allowed
 d={'op':'inject','dataset':'ai_equity_alpha','field':'debt_coverage_ratio_metric2','type':'VECTOR','exprs':[case['expr']],'extra_fields':['cashflow_stability_score',case['extra']],'settings':a['settings'],'strong':True,'note':'credit_pc_legs_20261130 '+case['name']+' base=KPVbPvbN PC=0.7187; research only, no submission','by':'Codex'};assert not P.validate_directive(d);case['directive']=d
(O/'plan.json').write_text(json.dumps({'base':'KPVbPvbN','base_pc':.7187,'cases':cases,'note':'Not free-only: original two fields are not in local free whitelist. Scheduler must respect available paid quota. Do not infer that queuing means accepted simulation.'},ensure_ascii=False,indent=2))
with (R/'30_runs/smart_usa_d1_ra/ai/directives.jsonl').open('a') as f:
 for case in cases:f.write(json.dumps(case['directive'],ensure_ascii=False)+'\n')
(O/'queued.json').write_text(json.dumps({'time':datetime.datetime.now().astimezone().isoformat(),'count':len(cases)},indent=2));print('QUEUED',len(cases),'same-dataset PC experiments; not necessarily posted yet')
