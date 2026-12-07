# -*- coding: utf-8 -*-
"""找「多地区同名字段」—— RA 的入场券。

规则（来自 2026-09 七轮实测，见 wqb-mining/memory/region-agnostic-alpha.md）
    RA 的 child 数量 = 字段有覆盖的地区数（上限 4：USA/EUR/ASI/GLB）。
    字段必须在**多个地区同名存在**，否则报 `must have more than one regions`。
    `ai_equity_alpha` 没有 GLB/DEU ⇒ 结构上永远只能出 3 个 child。

本脚本从 36.6 万条字段里筛：同名出现在 ≥N 个目标地区、users 低、覆盖率够。
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "fields.sqlite"
TARGET = ("USA", "EUR", "ASI", "GLB")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--regions", default="4", help="至少出现在几个目标地区（默认 4）")
    ap.add_argument("--max-users", type=int, default=0, help="各地区 users 上限")
    ap.add_argument("--min-cov", type=float, default=0.80, help="各地区最小覆盖率")
    ap.add_argument("--type", default="", help="只留某类型（VECTOR/MATRIX）")
    ap.add_argument("--ds", default="", help="只留某数据集")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--order", default="users", choices=["users", "cov", "field"])
    a = ap.parse_args(argv)

    need = int(a.regions)
    con = sqlite3.connect(DB)
    # 36 万行 group by 会落临时文件；Windows 下临时目录不可写时报
    # "unable to open database file"（不是主库打不开）。强制放内存。
    con.execute("PRAGMA temp_store=MEMORY")
    q = f"""
        select field,
               count(distinct region) as nreg,
               group_concat(region)   as regs,
               max(users)             as u,
               min(cov)               as cov_min,
               min(type)              as typ,
               min(ds)                as ds
        from fields
        where region in ({",".join("?" * len(TARGET))})
          and cov >= ? and users <= ?
          {("and type = ?" if a.type else "")}
          {("and ds = ?" if a.ds else "")}
        group by field
        having nreg >= ?
        order by {("u asc, cov_min desc" if a.order == "users" else
                   "cov_min desc, u asc" if a.order == "cov" else "field")}
        limit ?
    """
    params = list(TARGET) + [a.min_cov, a.max_users]
    if a.type:
        params.append(a.type)
    if a.ds:
        params.append(a.ds)
    params += [need, a.limit]

    rows = con.execute(q, params).fetchall()
    con.close()

    print(f"{'field':<52} {'n':>2} {'users':>6} {'cov':>6} {'type':<7} {'ds':<22} regions")
    for f, n, regs, u, cov, typ, ds in rows:
        print(f"{f:<52} {n:>2} {u:>6} {cov:>6.3f} {str(typ):<7} {str(ds):<22} {regs}")
    print(f"\n共 {len(rows)} 条（need={need} regions, users<={a.max_users}, cov>={a.min_cov}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
