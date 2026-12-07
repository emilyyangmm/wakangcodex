# -*- coding: utf-8 -*-
"""字段家底统计：USA 到底有多少字段、多少可用、多少还没人用。

数据源：foundation/fields.sqlite（来自 2026-10-17 的 366k 全量导出快照）
注意：平台 `/data-fields` 的 count 会被封顶在 10000，不能用来数总量。

用法
    python tools/field_stats.py
    python tools/field_stats.py --region GLB
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "fields.sqlite"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="USA")
    a = ap.parse_args(argv)

    con = sqlite3.connect(DB)
    R = a.region

    total = con.execute("SELECT COUNT(*) FROM fields WHERE region=?", (R,)).fetchone()[0]
    print(f"=== {R} 字段总览（本地索快照）===")
    print(f"字段记录总数：{total:,}")

    print("\n[按类型]")
    for t, n in con.execute(
            "SELECT type, COUNT(*) FROM fields WHERE region=? GROUP BY type ORDER BY 2 DESC", (R,)):
        print(f"  {t or '?':<10}{n:>8,}  {n/total*100:>5.1f}%")

    print("\n[按数据集]")
    ds = con.execute("SELECT COUNT(DISTINCT ds) FROM fields WHERE region=?", (R,)).fetchone()[0]
    print(f"  数据集数量：{ds}")

    print("\n[按覆盖率]")
    for lo, hi, label in [(0, 0.5, "<50%"), (0.5, 0.9, "50~90%"), (0.9, 0.99, "90~99%"),
                          (0.99, 1.01, "≥99%")]:
        n = con.execute("SELECT COUNT(*) FROM fields WHERE region=? AND cov>=? AND cov<?",
                        (R, lo, hi)).fetchone()[0]
        print(f"  {label:<10}{n:>8,}")

    print("\n[按使用人数 u]")
    for lo, hi, label in [(0, 1, "u = 0"), (1, 6, "1 ~ 5"), (5, 21, "6 ~ 20"),
                          (20, 101, "21 ~ 100"), (100, 10**9, "> 100")]:
        n = con.execute("SELECT COUNT(*) FROM fields WHERE region=? AND users>=? AND users<?",
                        (R, lo, hi)).fetchone()[0]
        print(f"  {label:<10}{n:>8,}")

    print("\n[可用性交叉：覆盖率 ≥95% 且 类型=MATRIX]")
    for label, cond in [
        ("全部", "1=1"),
        ("u = 0", "users=0"),
        ("u ≤ 5", "users<=5"),
        ("u ≤ 20", "users<=20"),
    ]:
        n = con.execute(
            f"SELECT COUNT(*) FROM fields WHERE region=? AND type='MATRIX' AND cov>=0.95 AND {cond}",
            (R,)).fetchone()[0]
        print(f"  {label:<10}{n:>8,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
