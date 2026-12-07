import pathlib,json,re,sqlite3,csv
root=pathlib.Path.cwd();known={};cache=root/'30_runs/platform_alphas.jsonl';flat={a['id']:a for a in map(json.loads,cache.read_text().splitlines())};idre=re.compile(r'^[A-Za-z0-9]{8}$')
def push(i,v,src):
 if isinstance(i,str) and idre.match(i) and isinstance(v,(int,float)) and .01<v<=.7:known.setdefault(i,[]).append((v,src))
def visit(d,src,aid=None):
 if isinstance(d,dict):
  aid=next((d[k] for k in ['aid','alpha','alpha_id','id'] if isinstance(d.get(k),str) and idre.match(d[k])),aid)
  for k in ['pc','pc_value','prod_correlation','prod_corr']:push(aid,d.get(k),src)
  if d.get('kind')=='prod' or (d.get('schema') or {}).get('name')=='prodCorrelation':push(aid,d.get('max'),src)
  if d.get('name')=='PROD_CORRELATION':push(aid,d.get('value'),src)
  for k,v in d.items():
   if isinstance(v,(dict,list)):visit(v,src,k if idre.match(k) else aid)
 elif isinstance(d,list):
  for v in d:visit(v,src,aid)
for base in ['tracking','30_runs']:
 for p in (root/base).rglob('*.json'):
  if not any(w in str(p).lower() for w in ['pc','correlation','submit','success','rejection']):continue
  if p.stat().st_size>8_000_000:continue
  try:visit(json.loads(p.read_text()),str(p.relative_to(root)),p.stem[:8] if idre.match(p.stem[:8]) else None)
  except (ValueError,TypeError,AttributeError):continue
con=sqlite3.connect(root/'foundation/fields.sqlite');f2ds=dict(con.execute("select field,ds from fields where region='USA'"));groups={'industry','sector','subindustry','exchange','country','currency','market'};result=[]
for i,vals in known.items():
 a=flat.get(i,{})
 if a.get('region')!='USA' or a.get('mode')!='FULL' or a.get('type')!='REGULAR':continue
 if a.get('sharpe',0)<1.58 or a.get('fitness',0)<1 or not .15<=a.get('turnover',0)<=.30:continue
 if any(c.get('result')=='FAIL' for c in a.get('checks',[])):continue
 fs=set(re.findall(r'\b\w+\b',a.get('code','')))&set(f2ds)-groups;ds={f2ds[f] for f in fs};result.append({'alpha':i,'pc_cached':max(v[0] for v in vals),'sharpe':a['sharpe'],'fitness':a['fitness'],'turnover':a['turnover'],'datasets':sorted(ds),'sources':[v[1] for v in vals][:3]})
result.sort(key=lambda a:(len(a['datasets']),a['pc_cached'],-a['fitness']));out=root/'tracking/continuous_theme_20261129/cached_lowpc_candidates.json';out.write_text(json.dumps(result,indent=2));print('KNOWN_LOWPC',len(known),'FILTERED',len(result));print(json.dumps(result[:15],ensure_ascii=False,indent=2))
