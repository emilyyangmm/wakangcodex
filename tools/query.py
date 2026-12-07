# -*- coding: utf-8 -*-
"""基础层查询器 —— 让「查字段 / 查算子 / 查门槛」变成一条命令，而不是凭记忆。

用法
    python tools/query.py field mdl238_global_rank          # 该字段在所有区的存在性/拥挤度
    python tools/query.py fields --region USA --type MATRIX --max-users 5 --min-cov 0.95
    python tools/query.py fields --region IND --ds model238 --order users
    python tools/query.py ds --region USA --max-users 5      # 按数据集汇总「还剩多少处女字段」
    python tools/query.py ops --search ts_                   # 算子签名/参数/scope
    python tools/query.py gates                              # 全部阈值
    python tools/query.py check --file checks.json --region USA --channel PP

设计原则：**任何批次发模拟前，先跑这里。** 不要再"感觉这个字段应该能用"。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "fields.sqlite"
OPS = ROOT / "foundation" / "operators.json"


def _con() -> sqlite3.Connection:
    if not DB.exists():
        sys.exit(f"❌ 字段库不存在：{DB}\n先跑 python tools/build_foundation.py")
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def cmd_field(args) -> int:
    con = _con()
    rows = con.execute(
        "SELECT region, field, type, ds, cov, users, alphas, pm FROM fields "
        "WHERE field LIKE ? ORDER BY users DESC", (f"%{args.name}%",)
    ).fetchall()
    if not rows:
        print(f"❌ 库里没有匹配 `{args.name}` 的字段（可能拼错，或该区确实没上架）")
        return 1
    print(f"{'region':<10}{'field':<48}{'type':<9}{'ds':<18}{'cov':>6}{'users':>8}{'alphas':>9}{'pm':>6}")
    for r in rows:
        print(f"{r['region']:<10}{r['field']:<48}{r['type'] or '':<9}{r['ds'] or '':<18}"
              f"{(r['cov'] if r['cov'] is not None else -1):>6.3f}{r['users'] or 0:>8}"
              f"{r['alphas'] or 0:>9}{(r['pm'] if r['pm'] is not None else 0):>6.2f}")
    print(f"\n共 {len(rows)} 条记录 / {len({r['region'] for r in rows})} 个 region")
    return 0


def cmd_fields(args) -> int:
    con = _con()
    where, params = ["1=1"], []
    if args.region:
        where.append("region = ?")
        params.append(args.region)
    if args.type:
        where.append("type = ?")
        params.append(args.type.upper())
    if args.ds:
        where.append("ds = ?")
        params.append(args.ds)
    if args.cat:
        where.append("cat = ?")
        params.append(args.cat)
    if args.max_users is not None:
        where.append("users <= ?")
        params.append(args.max_users)
    if args.min_users is not None:
        where.append("users >= ?")
        params.append(args.min_users)
    if args.min_cov is not None:
        where.append("cov >= ?")
        params.append(args.min_cov)
    order = {"users": "users ASC", "alphas": "alphas ASC", "cov": "cov DESC",
             "pm": "pm DESC", "field": "field ASC"}.get(args.order, "users ASC")
    sql = (f"SELECT region, field, type, ds, cov, users, alphas, pm FROM fields "
           f"WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ?")
    params.append(args.limit)
    rows = con.execute(sql, params).fetchall()
    if not rows:
        print("（无结果）放宽条件再试：--min-cov / --max-users")
        return 1
    print(f"{'field':<52}{'type':<9}{'ds':<20}{'cov':>6}{'users':>7}{'pm':>6}")
    for r in rows:
        print(f"{r['field']:<52}{r['type'] or '':<9}{r['ds'] or '':<20}"
              f"{(r['cov'] or 0):>6.3f}{r['users'] or 0:>7}{(r['pm'] or 0):>6.2f}")
    total = con.execute(
        f"SELECT COUNT(*) FROM fields WHERE {' AND '.join(where)}", params[:-1]
    ).fetchone()[0]
    print(f"\n命中 {total} 个，显示前 {len(rows)} 个（--limit 调整）")
    return 0


def cmd_ds(args) -> int:
    con = _con()
    where, params = ["region = ?", "type = 'MATRIX'"], [args.region]
    if args.min_cov is not None:
        where.append("cov >= ?")
        params.append(args.min_cov)
    if args.max_users is not None:
        where.append("users <= ?")
        params.append(args.max_users)
    sql = (f"SELECT ds, COUNT(*) n, AVG(users) au, MAX(pm) pm FROM fields "
           f"WHERE {' AND '.join(where)} GROUP BY ds ORDER BY n DESC LIMIT ?")
    rows = con.execute(sql, params + [args.limit]).fetchall()
    print(f"{'dataset':<24}{'可用字段':>8}{'平均users':>11}{'最大pm':>8}")
    for r in rows:
        print(f"{r['ds'] or '?':<24}{r['n']:>8}{r['au']:>11.1f}{(r['pm'] or 0):>8.2f}")
    print(f"\n口径：region={args.region} / MATRIX / cov>={args.min_cov} / users<={args.max_users}")
    return 0


def cmd_ops(args) -> int:
    if not OPS.exists():
        sys.exit(f"❌ 算子库不存在：{OPS}")
    ops = json.loads(OPS.read_text(encoding="utf-8"))
    if args.search:
        q = args.search.lower()
        ops = [o for o in ops if q in o["name"].lower() or q in o["description"].lower()]
    if not ops:
        print("（无匹配算子）")
        return 1
    for o in ops[: args.limit]:
        print(f"{o['name']:<26}{','.join(o['scope'])}")
        print(f"    {o['definition'][:150]}")
        if o["description"]:
            print(f"    {o['description'][:160]}")
    print(f"\n共 {len(ops)} 个（显示 {min(len(ops), args.limit)}）")
    return 0


def cmd_gates(args) -> int:
    sys.path.insert(0, str(ROOT / "foundation"))
    import gates  # noqa: E402
    import channels  # noqa: E402
    print("平台硬门 PLATFORM :", gates.PLATFORM)
    print("内部闸   INTERNAL :", gates.INTERNAL, "（主推口径）")
    print("目标线   TARGET   :", gates.TARGET, "（主动追求）")
    print("基础指标          :", f"Sharpe>={gates.SHARPE_MIN} Fitness>={gates.FITNESS_MIN} "
                                f"ROBUST>={gates.ROBUST_MIN} LADDER>={gates.LADDER_MIN}")
    print("换手上限          :", gates.TURNOVER_CAP)
    print("质量地板          :", gates.QUALITY_FLOOR)
    print("参数形态闸        :", gates.PARAM_SHAPE)
    print("PP 门槛           :", channels.PP_GATE)
    print("\n通道说明：")
    for k, v in channels.CHANNEL_DESC.items():
        print(f"  {k:<8}{v}")
    return 0


def cmd_check(args) -> int:
    sys.path.insert(0, str(ROOT / "foundation"))
    import channels  # noqa: E402
    data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    checks = data.get("checks") or data.get("is", {}).get("checks") or data
    metrics = data.get("metrics") or {}
    print(channels.compare(checks, args.region, metrics))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="BRAIN 基础层查询器")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("field", help="按名字查字段（跨区）")
    p.add_argument("name")
    p.set_defaults(func=cmd_field)

    p = sub.add_parser("fields", help="按条件筛字段")
    p.add_argument("--region", default="USA")
    p.add_argument("--type", default="MATRIX")
    p.add_argument("--ds")
    p.add_argument("--cat")
    p.add_argument("--max-users", type=int)
    p.add_argument("--min-users", type=int)
    p.add_argument("--min-cov", type=float)
    p.add_argument("--order", default="users", choices=["users", "alphas", "cov", "pm", "field"])
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(func=cmd_fields)

    p = sub.add_parser("ds", help="按数据集汇总可用字段")
    p.add_argument("--region", default="USA")
    p.add_argument("--max-users", type=int, default=5)
    p.add_argument("--min-cov", type=float, default=0.95)
    p.add_argument("--limit", type=int, default=25)
    p.set_defaults(func=cmd_ds)

    p = sub.add_parser("ops", help="查算子签名")
    p.add_argument("--search")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_ops)

    p = sub.add_parser("gates", help="打印全部门槛")
    p.set_defaults(func=cmd_gates)

    p = sub.add_parser("check", help="按通道判定一组 checks")
    p.add_argument("--file", required=True)
    p.add_argument("--region", default="USA")
    p.add_argument("--channel", default="REGULAR", choices=["REGULAR", "PP", "PPAC"])
    p.set_defaults(func=cmd_check)

    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
