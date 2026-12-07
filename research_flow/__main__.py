"""Run from project root: python3 -m research_flow --help."""
import argparse
import json
import sys
import time
from pathlib import Path
from .store import Store, encode
from .knowledge import Knowledge, sync
from .runner import tick, next_packet
from .templates import Templates
from .forum import Forum


def main(argv=None):
    p=argparse.ArgumentParser(description='本地研究流程：默认只读影子运行，不发模拟/提交请求')
    p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument('--plans',nargs='+',default=['usa_d1_ra','usa_d1_opt'])
    sub=p.add_subparsers(dest='command',required=True)
    for cmd in ['init','sync','status','tasks','tick','pause','resume','quarantine']:
        sub.add_parser(cmd)
    f=sub.add_parser('fields'); f.add_argument('query',nargs='?',default='')
    f.add_argument('--region');f.add_argument('--dataset');f.add_argument('--type',dest='field_type')
    f.add_argument('--limit',type=int,default=20)
    r=sub.add_parser('rules');r.add_argument('query');r.add_argument('--limit',type=int,default=20)
    n=sub.add_parser('next');n.add_argument('--owner',required=True);n.add_argument('--role',choices=['breadth','depth','review','memory'])
    e=sub.add_parser('evidence');e.add_argument('path',type=Path)
    done=sub.add_parser('finish');done.add_argument('id',type=int);done.add_argument('--owner',required=True)
    done.add_argument('--claim-token',required=True)
    done.add_argument('--result',type=Path,required=True);done.add_argument('--evidence',nargs='+',required=True)
    rev=sub.add_parser('review');rev.add_argument('id',type=int);rev.add_argument('--reviewer',required=True)
    rev.add_argument('--approve',action='store_true');rev.add_argument('--note',required=True)
    rev.add_argument('--checks',type=Path,help='JSON对象，evidence/scope/rules均为true才能通过')
    lesson=sub.add_parser('remember');lesson.add_argument('--body',required=True);lesson.add_argument('--scope',required=True)
    lesson.add_argument('--tasks',nargs='+',type=int,required=True);lesson.add_argument('--kind',choices=['FACT','LESSON'],default='FACT')
    rnd=sub.add_parser('round');rnd.add_argument('direction');rnd.add_argument('--valid',action='store_true');rnd.add_argument('--improved',action='store_true')
    watch=sub.add_parser('watch');watch.add_argument('--interval',type=int,default=60)
    watch.add_argument('--cycles',type=int,default=1,help='有限轮数；0为持续运行，可Ctrl-C退出')
    sub.add_parser('templates')
    sub.add_parser('forum-status')
    sub.add_parser('forum-index')
    fs=sub.add_parser('forum');fs.add_argument('query');fs.add_argument('--limit',type=int,default=10)
    fc=sub.add_parser('forum-check');fc.add_argument('--expr',required=True);fc.add_argument('--fields',nargs='+',required=True)
    ta=sub.add_parser('template-add');ta.add_argument('file',type=Path);ta.add_argument('--parent')
    te=sub.add_parser('template-evaluate');te.add_argument('id');te.add_argument('--tasks',nargs='+',type=int,required=True);te.add_argument('--reviewer',required=True)
    live=sub.add_parser('run',help='用已登录Codex做一轮研究与独立审查；不发模拟')
    live.add_argument('--role',choices=['breadth','depth','memory'])
    live.add_argument('--max-repairs',type=int,choices=[0,1,2],default=1)
    rp=sub.add_parser('repair');rp.add_argument('task_id',type=int)
    capture=sub.add_parser('forum-ingest',help='导入浏览器MCP读取的帖子或有明确标记的摘要')
    capture.add_argument('file',type=Path)
    tr=sub.add_parser('template-record');tr.add_argument('task_id',type=int)
    args=p.parse_args(argv)
    try:
        k=Knowledge(args.root)
        with Store(args.root/'30_runs/research_flow/flow.sqlite',args.root) as s:
            cmd=args.command
            if cmd in ['run','repair']:
                from .live import run_round,repair_round
                from .model import CodexClient
                import tempfile
                client=CodexClient(Path(tempfile.gettempdir())/'brain-flow-codex-context')
                if cmd=='repair':out=repair_round(s,client,args.task_id)
                else:
                    out=run_round(s,client,role=args.role)
                    attempts=[out]
                    for _ in range(args.max_repairs):
                        if out.get('state')!='REJECTED':break
                        out=repair_round(s,client,out['task_id'])
                        attempts.append(out)
                    out=dict(out,attempts=attempts)
            elif cmd=='forum-ingest':out=Forum(s).ingest_mcp(json.loads(args.file.read_text(encoding='utf-8')))
            elif cmd=='template-record':out=Templates(s).record_task(args.task_id)
            elif cmd=='templates':out=Templates(s).list()
            elif cmd=='forum-status':out=Forum(s).info()
            elif cmd=='forum-index':out=Forum(s).index()
            elif cmd=='forum':out=Forum(s).search(args.query,args.limit)
            elif cmd=='forum-check':out=Forum(s).compare(args.expr,args.fields)
            elif cmd=='template-add':out=Templates(s).register(json.loads(args.file.read_text()),args.parent)
            elif cmd=='template-evaluate':out=Templates(s).evaluate(args.id,args.tasks,args.reviewer)
            elif cmd=='fields':out=k.fields(args.query,args.region,args.dataset,args.field_type,args.limit)
            elif cmd=='rules':out=k.rules(args.query,args.limit)
            elif cmd in ['init','status']:out=dict(s.stats(),catalog=k.counts())
            elif cmd=='tasks':out=s.tasks()
            elif cmd=='quarantine':out=[dict(r) for r in s.con.execute('SELECT * FROM quarantine')]
            elif cmd=='sync':out=sync(s,args.plans)
            elif cmd=='tick':out=tick(s,args.plans)
            elif cmd in ['pause','resume']:
                s.pause(cmd=='pause');out=s.stats()
            elif cmd=='next':out=next_packet(s,args.owner,args.role)
            elif cmd=='evidence':out={'id':s.add_evidence(args.path)}
            elif cmd=='finish':
                result=json.loads(args.result.read_text(encoding='utf-8'))
                s.finish(args.id,args.owner,result,args.evidence,claim_token=args.claim_token);out=s.task(args.id)
            elif cmd=='review':
                checks=json.loads(args.checks.read_text()) if args.checks else None
                s.review(args.id,args.reviewer,args.approve,args.note,checks);out=s.task(args.id)
            elif cmd=='remember':out={'id':s.add_lesson(args.body,args.scope,args.tasks,args.kind)}
            elif cmd=='round':
                s.record_round(args.direction,args.improved,args.valid);out=s.stats()
            elif cmd=='watch':
                if args.interval<5 or args.cycles<0:raise ValueError('interval>=5, cycles>=0 required')
                cycle=0
                while args.cycles==0 or cycle<args.cycles:
                    print(encode(tick(s,args.plans)),flush=True);cycle+=1
                    if args.cycles==0 or cycle<args.cycles:time.sleep(args.interval)
                return 0
            print(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False))
        return 0
    except (ValueError,OSError) as exc:
        print(json.dumps({'error':str(exc)},ensure_ascii=False),file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130

if __name__=='__main__':raise SystemExit(main())
