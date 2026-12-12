"""Transactional local tasks and evidence. No network or live-worker writes."""
import hashlib
import json
import sqlite3
import time
import uuid
from pathlib import Path


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


class Store:
    def __init__(self, path, root):
        self.root = Path(root).resolve()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(path, timeout=20)
        self.con.row_factory = sqlite3.Row
        self.con.execute('PRAGMA journal_mode=WAL')
        self.con.execute('PRAGMA foreign_keys=ON')
        self.con.executescript('''
        CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS tasks(
          id INTEGER PRIMARY KEY,key TEXT UNIQUE NOT NULL,role TEXT NOT NULL,
          direction TEXT NOT NULL,payload TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'QUEUED',
          owner TEXT,lease REAL,attempts INTEGER DEFAULT 0,result TEXT,
          evidence TEXT NOT NULL DEFAULT '[]',created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,task INTEGER,kind TEXT,body TEXT,at REAL);
        CREATE TABLE IF NOT EXISTS evidence(id TEXT PRIMARY KEY,path TEXT,digest TEXT,size INTEGER);
        CREATE TABLE IF NOT EXISTS reviews(id INTEGER PRIMARY KEY,task INTEGER,reviewer TEXT,
          approved INTEGER,note TEXT,checks TEXT,at REAL);
        CREATE TABLE IF NOT EXISTS directions(key TEXT PRIMARY KEY,last_claim REAL DEFAULT 0,
          no_improvement INTEGER DEFAULT 0,cool_until REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS cohorts(key TEXT PRIMARY KEY,last_claim REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS coverage(key TEXT PRIMARY KEY,status TEXT,source TEXT);
        CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY,body TEXT,scope TEXT,
          kind TEXT,status TEXT,tasks TEXT,created REAL);
        CREATE TABLE IF NOT EXISTS quarantine(source TEXT PRIMARY KEY,reason TEXT,at REAL);
        CREATE TABLE IF NOT EXISTS cursors(source TEXT PRIMARY KEY,offset INTEGER DEFAULT 0);
        ''')

        columns={r[1] for r in self.con.execute('PRAGMA table_info(tasks)')}
        if 'claim_token' not in columns:
            self.con.execute('ALTER TABLE tasks ADD COLUMN claim_token TEXT')
            self.con.commit()
        if 'cohort' not in columns:
            self.con.execute('ALTER TABLE tasks ADD COLUMN cohort TEXT')
            for row in self.con.execute('SELECT t.id,t.direction,t.payload,d.last_claim FROM tasks t JOIN directions d ON d.key=t.direction').fetchall():
                payload=json.loads(row['payload'])
                parts=row['direction'].split('/')
                cohort=payload.get('dataset') or (parts[1] if len(parts)>1 else parts[0])
                self.con.execute('UPDATE tasks SET cohort=? WHERE id=?',(cohort,row['id']))
                self.con.execute('INSERT INTO cohorts VALUES(?,?) ON CONFLICT(key) DO UPDATE SET last_claim=max(last_claim,excluded.last_claim)',(cohort,row['last_claim']))
            self.con.commit()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.con.close()

    def event(self, task, kind, body=None, now=None):
        self.con.execute('INSERT INTO events(task,kind,body,at) VALUES(?,?,?,?)',
                         (task, kind, encode(body or {}), time.time() if now is None else now))

    def add_task(self, key, role, direction, payload):
        if role not in {'breadth','depth','review','memory'} or not key or not direction:
            raise ValueError('invalid task identity')
        with self.con:
            self.con.execute('INSERT OR IGNORE INTO directions(key) VALUES(?)', (direction,))
            parts=direction.split('/')
            cohort=payload.get('dataset') or (parts[1] if len(parts)>1 else parts[0])
            self.con.execute('INSERT OR IGNORE INTO cohorts(key) VALUES(?)',(cohort,))
            self.con.execute('INSERT OR IGNORE INTO tasks(key,role,direction,payload,created,cohort) VALUES(?,?,?,?,?,?)',
                             (key, role, direction, encode(payload), time.time(),cohort))
            return self.con.execute('SELECT id FROM tasks WHERE key=?', (key,)).fetchone()[0]

    def pause(self, value):
        with self.con:
            self.con.execute("INSERT OR REPLACE INTO config VALUES('paused',?)", (str(int(value)),))

    def paused(self):
        row = self.con.execute("SELECT value FROM config WHERE key='paused'").fetchone()
        return bool(row and row[0] == '1')

    def claim(self, owner, now=None, lease=900, role=None, task_id=None):
        now = time.time() if now is None else now
        if not owner or lease <= 0:
            raise ValueError('owner and positive lease required')
        self.con.execute('BEGIN IMMEDIATE')
        try:
            if self.paused():
                self.con.commit()
                return None
            # Expired workers lose ownership; stale completion will be rejected.
            self.con.execute("UPDATE tasks SET state='QUEUED',owner=NULL,lease=NULL,claim_token=NULL WHERE state='RUNNING' AND lease<=? AND attempts<3", (now,))
            self.con.execute("UPDATE tasks SET state='BLOCKED',lease=NULL WHERE state='RUNNING' AND lease<=? AND attempts>=3", (now,))
            row = self.con.execute('''SELECT t.* FROM tasks t JOIN directions d ON d.key=t.direction JOIN cohorts c ON c.key=t.cohort
                WHERE t.state='QUEUED' AND d.cool_until<=? AND (? IS NULL OR t.role=?) AND (? IS NULL OR t.id=?)
                ORDER BY c.last_claim,d.last_claim,t.id LIMIT 1''', (now, role, role, task_id, task_id)).fetchone()
            if row is None:
                self.con.commit()
                return None
            self.con.execute("UPDATE tasks SET state='RUNNING',owner=?,lease=?,claim_token=?,attempts=attempts+1 WHERE id=?", (owner, now+lease, uuid.uuid4().hex, row['id']))
            self.con.execute('UPDATE directions SET last_claim=? WHERE key=?', (now, row['direction']))
            self.con.execute('UPDATE cohorts SET last_claim=? WHERE key=?',(now,row['cohort']))
            self.event(row['id'], 'claimed', {'owner':owner}, now)
            self.con.commit()
            return self.task(row['id'])
        except BaseException:
            self.con.rollback()
            raise

    def task(self, tid):
        row = self.con.execute('SELECT * FROM tasks WHERE id=?', (tid,)).fetchone()
        if row is None:
            raise ValueError('task not found')
        value = dict(row)
        for k in ['payload','evidence','result']:
            value[k] = json.loads(value[k]) if value[k] else None
        return value

    def tasks(self):
        return [self.task(r[0]) for r in self.con.execute('SELECT id FROM tasks ORDER BY id')]

    def safe_path(self, path):
        path = Path(path).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise ValueError('evidence must be an existing project file')
        if path.suffix.lower() not in {'.json','.jsonl','.md','.txt'} and not path.name.endswith('.json.gz'):
            raise ValueError('unsupported evidence type')
        # Never ingest credential files even if they live in the project.
        if any(word in path.name.lower() for word in ['cred','secret','token','.env','cookie']):
            raise ValueError('sensitive source')
        return path

    def add_evidence(self, path):
        path = self.safe_path(path)
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        eid = hashlib.sha256((str(path)+digest).encode()).hexdigest()
        with self.con:
            self.con.execute('INSERT OR IGNORE INTO evidence VALUES(?,?,?,?)', (eid,str(path),digest,len(content)))
        return eid

    def check_evidence(self, ids):
        if not ids:
            raise ValueError('evidence required')
        for eid in ids:
            row = self.con.execute('SELECT * FROM evidence WHERE id=?', (eid,)).fetchone()
            if row is None:
                raise ValueError('unknown evidence')
            path = self.safe_path(row['path'])
            if hashlib.sha256(path.read_bytes()).hexdigest() != row['digest']:
                raise ValueError('evidence changed; re-check required')

    def finish(self, tid, owner, result, evidence, now=None, claim_token=None):
        now = time.time() if now is None else now
        if not isinstance(result, dict) or not str(result.get('summary','')).strip():
            raise ValueError('summary required')
        if len(result['summary']) > 1500:
            raise ValueError('handoff summary exceeds 1500 characters')
        self.check_evidence(evidence)
        with self.con:
            cur = self.con.execute("UPDATE tasks SET state='REVIEW_PENDING',result=?,evidence=?,lease=NULL WHERE id=? AND owner=? AND state='RUNNING' AND lease>? AND claim_token=?",
                                   (encode(result),encode(evidence),tid,owner,now,claim_token))
            if cur.rowcount != 1:
                raise ValueError('stale or invalid ownership')
            self.event(tid,'review_pending',{'owner':owner},now)

    def review(self, tid, reviewer, approve, note, checks=None):
        self.con.execute('BEGIN IMMEDIATE')
        try:
            t = self.task(tid)
            if t['state'] != 'REVIEW_PENDING' or not reviewer or reviewer == t['owner']:
                raise ValueError('independent reviewer required')
            if not note.strip():
                raise ValueError('review rationale required')
            if approve:
                self.check_evidence(t['evidence'])
                if not checks or not all(checks.get(k) is True for k in ['evidence','scope','rules']):
                    raise ValueError('explicit evidence/scope/rules checks required')
            self.con.execute('INSERT INTO reviews(task,reviewer,approved,note,checks,at) VALUES(?,?,?,?,?,?)',
                             (tid,reviewer,int(approve),note,encode(checks or {}),time.time()))
            self.con.execute('UPDATE tasks SET state=? WHERE id=?', ('APPROVED' if approve else 'REJECTED',tid))
            self.event(tid,'reviewed',{'reviewer':reviewer,'approved':approve})
            self.con.commit()
        except BaseException:
            self.con.rollback()
            raise

    def record_round(self, direction, improved, valid, now=None):
        if not valid:
            return
        now = time.time() if now is None else now
        with self.con:
            self.con.execute('INSERT OR IGNORE INTO directions(key) VALUES(?)',(direction,))
            row = self.con.execute('SELECT no_improvement FROM directions WHERE key=?',(direction,)).fetchone()
            n = 0 if improved else row[0]+1
            self.con.execute('UPDATE directions SET no_improvement=?,cool_until=? WHERE key=?',
                             (n, now+86400 if n>=2 else 0,direction))

    def add_lesson(self, body, scope, tasks, kind='FACT'):
        if kind not in {'FACT','LESSON'} or not body.strip() or not scope.strip() or not tasks:
            raise ValueError('scoped evidence-backed fact required')
        records = [self.task(t) for t in set(tasks)]
        if any(t['state']!='APPROVED' for t in records):
            raise ValueError('approved tasks required')
        for t in records:
            self.check_evidence(t['evidence'])
        if kind=='LESSON':
            controls = {t['result'].get('control_key') for t in records if t['result'].get('controlled') is True}
            if len(controls-{None,''}) < 2 or any(t['result'].get('counterexample') for t in records):
                raise ValueError('two distinct controls and no unresolved counterexample required')
        with self.con:
            cur = self.con.execute('INSERT INTO lessons(body,scope,kind,status,tasks,created) VALUES(?,?,?,?,?,?)',
                                   (body,scope,kind,'VERIFIED',encode(sorted(set(tasks))),time.time()))
            return cur.lastrowid

    def stats(self):
        model=self.con.execute("SELECT value FROM config WHERE key='model_status'").fetchone()
        bridge_table=self.con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='simulation_handoffs'").fetchone()
        published=self.con.execute("SELECT count(*) FROM simulation_handoffs WHERE state IN ('QUEUED','ACCEPTED','RUNNING','COMPLETED','TECHNICAL_PENDING','REJECTED_BY_WORKER')").fetchone()[0] if bridge_table else 0
        return {'paused':self.paused(), 'states':dict(self.con.execute('SELECT state,count(*) FROM tasks GROUP BY state').fetchall()),
                'coverage':dict(self.con.execute('SELECT status,count(*) FROM coverage GROUP BY status').fetchall()),
                'lessons':self.con.execute('SELECT count(*) FROM lessons').fetchone()[0],
                'quarantine':self.con.execute('SELECT count(*) FROM quarantine').fetchone()[0],
                'published_directives':published, 'mode':'shadow', 'model':model[0] if model else 'BLOCKED_MODEL_CONFIG'}
