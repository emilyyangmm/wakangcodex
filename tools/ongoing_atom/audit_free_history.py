"""Read-only historical evidence inventory; no API and no simulations."""
import pathlib,json,sqlite3,sys,collections
ROOT=pathlib.Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'tools'));import smart_policy as P
out=ROOT/'tracking/free_queue_continuous';out.mkdir(exist_ok=True)
zero=set(json.loads((ROOT/'foundation/free_fields_usa_top3000_d1.json').read_text())['zero_fields'])
c=sqlite3.connect(ROOT/'foundation/fields.sqlite');meta={r[0]:dict(zip(['dataset','category','coverage'],r[1:])) for r in c.execute("select field,ds,cat,cov from fields where region='USA'")};c.close()
def lines(p):
 if not p.exists():return
 for line in p.open():
  try:yield json.loads(line)
  except json.JSONDecodeError:continue
best={};seen=set();counts=collections.Counter()
for rp in (ROOT/'30_runs').glob('*/results.jsonl'):
 jp=rp.parent/'jobs.jsonl'
 if not jp.exists():continue
 jobs={x.get('job'):x for x in lines(jp)}
 for r in lines(rp):
  j=jobs.get(r.get('job'),{});st=j.get('settings',{});case=j.get('case',{});expr=case.get('expr','');fields=case.get('fields',[])
  if st.get('region')!='USA' or not expr or not fields or not P.uses_only(expr,zero):continue
  counts['free_results']+=1
  if any(meta.get(f,{}).get('category') in {'other','pv'} or meta.get(f,{}).get('dataset')=='model110' for f in fields):counts['excluded_category']+=1;continue
  if not all(f in meta for f in fields):continue
  sh=r.get('sharpe');fit=r.get('fitness');tv=r.get('turnover')
  if not all(isinstance(x,(int,float)) for x in [sh,fit,tv]):continue
  mode=st.get('simulationMode',r.get('mode','UNKNOWN'));key=(tuple(sorted(fields)),mode)
  counts['eligible_results']+=1;seen.update(fields)
  row={'fields':fields,'dataset':meta[fields[0]]['dataset'],'category':meta[fields[0]]['category'],'alpha':r.get('alpha'),'sharpe':sh,'fitness':fit,'turnover':tv,'mode':mode,'stage':j.get('stage',r.get('stage')),'expr':expr,'source':str(rp.relative_to(ROOT)),'settings':st}
  # Negative quick results retained separately; do not claim their inversion was tested.
  row['direction']='tested_positive' if sh>=0 else 'negative_needs_inversion_test'
  row['score']=abs(sh)*max(abs(fit),0.05)
  if key not in best or row['score']>best[key]['score']:best[key]=row
rows=sorted(best.values(),key=lambda x:-x['score'])
strong=[x for x in rows if x['mode']=='FULL' and x['sharpe']>=1.58 and x['fitness']>=1 and .15<=x['turnover']<=.3]
promising=[x for x in rows if abs(x['sharpe'])>=1.2 and abs(x['fitness'])>=.8]
first_signal=[x for x in promising if x.get('stage')=='FIRST']
(out/'history_first_order_signals.json').write_text(json.dumps(first_signal,ensure_ascii=False,indent=2))
summary={'counts':dict(counts),'distinct_eligible_free_fields_tested':len(seen),'full_metric_shortlist':len(strong),'promising_field_mode_pairs':len(promising),'first_order_signal_pairs':len(first_signal),'signal_threshold':{'abs_sharpe':1.2,'abs_fitness':0.8,'turnover_filter':False},'caution':'Local metrics only. FULL thresholds do not prove weight/2Y/subuniverse/PC/SC checks passed. QUICK is not FULL. Negative direction is untested. Free membership from dated local list.'}
(out/'history_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2));(out/'history_full_shortlist.json').write_text(json.dumps(strong,ensure_ascii=False,indent=2));(out/'history_promising.json').write_text(json.dumps(promising,ensure_ascii=False,indent=2))
text=['# 免费字段历史信号复盘','',json.dumps(summary,ensure_ascii=False),'','|字段|类别|模式|夏普|Fit|换手|Alpha|','|---|---|---|---:|---:|---:|---|']
for x in promising[:50]:text.append(f"|{x['fields'][0]}|{x['category']}|{x['mode']}|{x['sharpe']}|{x['fitness']}|{x['turnover']:.2%}|{x['alpha']}|")
(out/'历史免费字段信号.md').write_text('\n'.join(text));print(json.dumps(summary,ensure_ascii=False));print('TOP_FULL',json.dumps([{k:x[k] for k in ['fields','alpha','sharpe','fitness','turnover','category']} for x in strong[:8]],ensure_ascii=False))
