"""Read-only BRAIN account ingestion into a local SQLite research index.
No simulations, submissions, account updates, credentials or cookies persisted.
"""
import argparse,collections,datetime,hashlib,json,pathlib,re,sqlite3,time,fcntl
import requests
ROOT=pathlib.Path(__file__).resolve().parents[2];OUT=ROOT/'tracking/account_research';OUT.mkdir(exist_ok=True)
def now():return datetime.datetime.now().astimezone().isoformat()
def connect(path):
 db=sqlite3.connect(path);db.execute('PRAGMA journal_mode=WAL');db.executescript('''
 CREATE TABLE IF NOT EXISTS alphas(id TEXT PRIMARY KEY,created TEXT,modified TEXT,status TEXT,color TEXT,type TEXT,region TEXT,universe TEXT,delay INTEGER,mode TEXT,expr TEXT,expr_hash TEXT,config_hash TEXT,sharpe REAL,fitness REAL,turnover REAL,atom INTEGER,hard_fail INTEGER,pending INTEGER,weight_pass INTEGER,recent_pass INTEGER,raw TEXT,fetched TEXT);
 CREATE INDEX IF NOT EXISTS signal_metrics ON alphas(sharpe,fitness);
 CREATE INDEX IF NOT EXISTS duplicate_config ON alphas(config_hash);
 CREATE TABLE IF NOT EXISTS alpha_fields(alpha TEXT,field TEXT,dataset TEXT,category TEXT,PRIMARY KEY(alpha,field));
 CREATE INDEX IF NOT EXISTS field_lookup ON alpha_fields(field);
 CREATE TABLE IF NOT EXISTS alpha_operators(alpha TEXT,operator TEXT,PRIMARY KEY(alpha,operator));
 CREATE TABLE IF NOT EXISTS sync_windows(status TEXT PRIMARY KEY,before_date TEXT);
 CREATE TABLE IF NOT EXISTS sync_state(status TEXT PRIMARY KEY,next_offset INTEGER DEFAULT 0,complete INTEGER DEFAULT 0,total INTEGER,updated TEXT);
 ''');return db

def ingest(db,a,meta):
 aid=a.get('id')
 if not aid:return
 st=a.get('settings') or {};v=a.get('is') or {};reg=a.get('regular') or {};expr=reg.get('code','') if isinstance(reg,dict) else str(reg);checks=v.get('checks') or [];eh=hashlib.sha256(re.sub(r'\s+','',expr).encode()).hexdigest();ch=hashlib.sha256((eh+json.dumps(st,sort_keys=True,separators=(',',':'))).encode()).hexdigest()
 passed=lambda name:int(any(c.get('name')==name and c.get('result')=='PASS' for c in checks))
 values=(aid,a.get('dateCreated'),a.get('dateModified'),a.get('status'),a.get('color'),a.get('type'),st.get('region'),st.get('universe'),st.get('delay'),st.get('simulationMode'),expr,eh,ch,v.get('sharpe'),v.get('fitness'),v.get('turnover'),int(any(c.get('id')=='DATA_USAGE:SINGLE_DATA_SET' for c in a.get('classifications',[]))),sum(c.get('result')=='FAIL' for c in checks),sum(c.get('result') in ('PENDING','ERROR') for c in checks),passed('CONCENTRATED_WEIGHT'),passed('LOW_2Y_SHARPE'),json.dumps(a,ensure_ascii=False),now())
 db.execute('INSERT OR REPLACE INTO alphas VALUES('+','.join('?' for _ in values)+')',values)
 # Related rows are replaced by keyed upserts; no user files or historical logs deleted.
 for f in (set(re.findall(r'\b[A-Za-z_]\w*\b',expr)) & meta.keys()) - {'industry','subindustry','sector','exchange','country','market'}:
  ds,cat=meta[f];db.execute('INSERT OR REPLACE INTO alpha_fields VALUES(?,?,?,?)',(aid,f,ds,cat))
 for op in set(re.findall(r'\b([A-Za-z_]\w*)\s*\(',expr)):db.execute('INSERT OR IGNORE INTO alpha_operators VALUES(?,?)',(aid,op))

def report(db):
 total=db.execute('SELECT count(*) FROM alphas').fetchone()[0]
 rows=db.execute('''SELECT id,sharpe,fitness,turnover,mode,hard_fail,pending,weight_pass,recent_pass FROM alphas a WHERE sharpe>=1.2 AND fitness>=0.8 AND coalesce(color,'')!='RED' AND NOT EXISTS(SELECT 1 FROM alpha_fields f WHERE f.alpha=a.id AND (category IN ('other','pv') OR dataset='model110')) ORDER BY fitness DESC,sharpe DESC''').fetchall()
 health={'updated':now(),'indexed_alphas':total,'seed_threshold':{'sharpe':1.2,'fitness':0.8},'signal_rows':len(rows),'duplicate_configuration_groups':db.execute('SELECT count(*) FROM (SELECT config_hash FROM alphas WHERE expr!="" GROUP BY config_hash HAVING count(*)>1)').fetchone()[0],'operator_types':db.execute('SELECT count(DISTINCT operator) FROM alpha_operators').fetchone()[0],'sync':db.execute('SELECT * FROM sync_state').fetchall(),'note':'Full backfill partitions API 10000-result windows by creation date. Signals are seeds, not all-checks-pass. Missing field classification is unresolved. Account API does not reliably identify originating computer.'}
 (OUT/'progress.json').write_text(json.dumps(health,ensure_ascii=False,indent=2))
 (OUT/'signals.json').write_text(json.dumps([dict(zip(['id','sharpe','fitness','turnover','mode','hard_fail','pending','weight_pass','recent_pass'],r)) for r in rows],ensure_ascii=False,indent=2))
 print('INDEX',total,'SIGNAL_ROWS',len(rows),flush=True)

def selftest():
 db=connect(':memory:');a={'id':'fixture','regular':{'code':'rank(test_field)'},'settings':{'region':'USA'},'is':{'sharpe':1.25,'fitness':.85,'checks':[{'name':'SELF_CORRELATION','result':'PENDING'}]}}
 ingest(db,a,{'test_field':('analyst_fixture','analyst')});ingest(db,a,{'test_field':('analyst_fixture','analyst')});assert db.execute('SELECT count(*) FROM alphas').fetchone()[0]==1;assert db.execute('SELECT pending FROM alphas').fetchone()[0]==1;assert db.execute('SELECT count(*) FROM alpha_fields').fetchone()[0]==1;assert db.execute('SELECT operator FROM alpha_operators').fetchone()[0]=='rank';print('SELFTEST PASS: idempotent ingestion, field/operator mapping, pending preserved')

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--selftest',action='store_true');ap.add_argument('--watch',action='store_true');args=ap.parse_args()
 if args.selftest:selftest();return
 lock=(OUT/'index.lock').open('w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 db=connect(OUT/'research.sqlite');db.execute("UPDATE alpha_fields SET category='group' WHERE field IN ('industry','subindustry','sector','exchange','country','market')");db.commit();m=sqlite3.connect(ROOT/'foundation/fields.sqlite');meta={f:(ds,cat) for f,ds,cat in m.execute("SELECT field,ds,cat FROM fields WHERE region='USA'")};m.close()
 creds=json.loads((pathlib.Path.home()/'secrets/platform-brain.json').read_text());s=requests.Session();s.auth=(creds.get('email') or creds.get('username'),creds['password']);del creds
 def auth():s.post('https://api.worldquantbrain.com/authentication',timeout=35).raise_for_status()
 auth()
 while True:
  for status in ['UNSUBMITTED','ACTIVE']:
   old=db.execute('SELECT next_offset,complete FROM sync_state WHERE status=?',(status,)).fetchone();offset=old[0] if old and not old[1] else 0;incremental=bool(old and old[1]);unchanged_pages=0
   window=db.execute('SELECT before_date FROM sync_windows WHERE status=?',(status,)).fetchone();before=window[0] if window and not incremental else None
   while True:
    try:
     params={'status':status,'order':'-dateCreated','limit':100,'offset':offset}
     if before:params['dateCreated<']=before
     r=s.get('https://api.worldquantbrain.com/users/self/alphas',params=params,timeout=45)
     if r.status_code==401:auth();continue
     if r.status_code==429:print('READ_BACKOFF',status,flush=True);time.sleep(max(60,float(r.headers.get('Retry-After') or 60)));continue
     r.raise_for_status();d=r.json();items=d.get('results',[]);known=all(db.execute('SELECT modified FROM alphas WHERE id=?',(a['id'],)).fetchone()==(a.get('dateModified'),) for a in items)
     for a in items:ingest(db,a,meta)
     total=d.get('count',offset+len(items));offset+=len(items);complete=not items or offset>=total
     if not incremental and total>=1000 and offset>=900 and items:
      next_before=items[-1].get('dateCreated')
      if not next_before:raise RuntimeError('Cannot partition account history without dateCreated')
      before=next_before;offset=db.execute('SELECT count(*) FROM alphas WHERE created=? AND status=?',(before,status)).fetchone()[0];complete=False
      db.execute('INSERT OR REPLACE INTO sync_windows VALUES(?,?)',(status,before))
      print('HISTORY_WINDOW',status,before,'tie_offset',offset,flush=True)
     db.execute('INSERT OR REPLACE INTO sync_state VALUES(?,?,?,?,?)',(status,offset,int(complete or incremental),total,now()));db.commit();report(db);print('PAGE',status,offset,'/',total,flush=True)
     unchanged_pages=unchanged_pages+1 if known else 0
     if complete or (incremental and unchanged_pages>=2):break
     time.sleep(5)
    except requests.RequestException as error:print('READ_RETRY',type(error).__name__,getattr(getattr(error,'response',None),'status_code',None),flush=True);time.sleep(60)
  if not args.watch:break
  time.sleep(45)
if __name__=='__main__':main()
