import pathlib,json,requests,time,sqlite3,concurrent.futures
R=pathlib.Path(__file__).resolve().parents[2];O=R/'tracking/cross_machine_20261130';O.mkdir(exist_ok=True)
c=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(c.get('email') or c.get('username'),c['password']);del c;s.post('https://api.worldquantbrain.com/authentication',timeout=35).raise_for_status()
ids=['1YG7YOgQ','legVeE0N','KPVbPvbN','9qGwq8r9','YPlgL0qM','58GkNEKN','WjYGXKnZ','RR51N6kz','ZYXnEYJ0','XgNnNdM8','WjYVApVo','kq8075G6','YP1A73Jq','ZYXo7VM1','omPYqjr6']
def get(a):
 r=s.get('https://api.worldquantbrain.com/alphas/'+a,timeout=40)
 if r.status_code!=200:return {'id':a,'http':r.status_code}
 d=r.json();(O/(a+'.json')).write_text(json.dumps(d,indent=2));v=d.get('is') or {};checks=v.get('checks',[])
 return {'id':a,'color':d.get('color'),'settings':d.get('settings'),'expr':(d.get('regular') or {}).get('code'),'sharpe':v.get('sharpe'),'fitness':v.get('fitness'),'turnover':v.get('turnover'),'fail':[x for x in checks if x.get('result')=='FAIL'],'weights':[x for x in checks if x.get('name')=='CONCENTRATED_WEIGHT'],'recent':[x for x in checks if x.get('name')=='LOW_2Y_SHARPE'],'pending':[x.get('name') for x in checks if x.get('result') in ['PENDING','ERROR']]}
rows=[]
with concurrent.futures.ThreadPoolExecutor(2) as pool:
 for x in pool.map(get,ids):
  rows.append(x);print(x['id'],x.get('http'),x.get('sharpe'),x.get('fitness'),x.get('turnover'),'FAIL',[f['name'] for f in x.get('fail',[])], 'RECENT',[(c.get('result'),c.get('value')) for c in x.get('recent',[])],flush=True)
(O/'review.json').write_text(json.dumps(rows,indent=2))
