# -*- coding: utf-8 -*-
"""按「字段说明」语义检索字段 —— 用机制找字段，而不是靠名字猜。

数据源：foundation/field_meta.sqlite（来自 366k 全量 xlsx，含字段说明与创建日期）

用法
    python tools/search_fields.py "efficiency"                     # 说明里含 efficiency
    python tools/search_fields.py "revision|surprise" --region USA --max-users 5
    python tools/search_fields.py "insider" --since 2025-01-01 --top 20
"""
from __future__ import annotations

import argparse
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "field_meta.sqlite"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pattern", help="正则；匹配字段说明（不区分大小写）")
    ap.add_argument("--region", default="USA")
    ap.add_argument("--type", default=None, help="MATRIX / VECTOR")
    ap.add_argument("--max-users", type=int, default=None)
    ap.add_argument("--min-cov", type=float, default=None)
    ap.add_argument("--since", default=None, help="创建日期 >= YYYY-MM-DD")
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args(argv)

    con = sqlite3.connect(DB)
    # 支持 a|b|c：拆成多个 LIKE 用 OR 连接（SQLite 的 LIKE 不是正则）
    terms = [t.strip() for t in a.pattern.split("|") if t.strip()]
    like = " OR ".join(["description LIKE ?"] * len(terms))
    where = [f"({like})", "region = ?"]
    args = [f"%{t}%" for t in terms] + [a.region]
    if a.type:
        where.append("type = ?"); args.append(a.type)
    if a.max_users is not None:
        where.append("users <= ?"); args.append(a.max_users)
    if a.min_cov is not None:
        where.append("sec_cov >= ?"); args.append(a.min_cov)
    if a.since:
        where.append("created >= ?"); args.append(a.since)

    sql = (f"SELECT field, dataset, type, ROUND(sec_cov,3), users, alphas, pm, created, description "
           f"FROM field_meta WHERE {' AND '.join(where)} "
           f"ORDER BY users ASC, sec_cov DESC LIMIT ?")
    rows = con.execute(sql, (*args, a.top)).fetchall()
    total = con.execute(
        f"SELECT COUNT(*) FROM field_meta WHERE {' AND '.join(where)}", args).fetchone()[0]

    print(f"匹配 {total} 条（显示 {len(rows)}）\n")
    for f, ds, t, cov, u, al, pm, cr, desc in rows:
        print(f"{f:<44}{ds or '':<22}{t:<8}cov {cov} u={u} a={al} pm={pm} {cr}")
        print(f"    {(desc or '')[:110]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
