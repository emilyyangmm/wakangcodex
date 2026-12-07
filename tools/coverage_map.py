# -*- coding: utf-8 -*-
"""遍历覆盖率地图 —— 回答「这个区域/数据集到底遍历了多少」。

为什么需要
    反复出现「跑了 40 条就说这个数据集没信号」。问题不在跑批，在于**没有分母**。
    本工具把「可用字段总数」和「已触达字段数」摆在一起，覆盖率不足时明确禁止下结论。

口径
    分母 = fields.sqlite 里该 region 下 cov >= --min-cov 的去重字段数
    分子 = traversed_index.tsv 里该 region 下出现过的去重字段数
    ⚠️ 分子只代表「触达」，不代表「测完」。测完要 coverage.py 判 COMPLETE。

用法
    python tools/coverage_map.py                    # 区域级
    python tools/coverage_map.py --by dataset       # 区域 × 数据集
    python tools/coverage_map.py --region GLB --by dataset
    python tools/coverage_map.py --json
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "fields.sqlite"
IDX = ROOT / "foundation" / "traversed_index.tsv"

# 低于这个覆盖率，不允许对外说「该区域/数据集没信号」
MIN_COVERAGE_TO_CONCLUDE = 5.0


def load_traversed() -> list[dict]:
    if not IDX.exists():
        return []
    with IDX.open(encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default=None)
    ap.add_argument("--by", choices=("region", "dataset"), default="region")
    ap.add_argument("--min-cov", type=float, default=0.9)
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    if not DB.exists():
        print(f"缺字段库 {DB}，先跑 tools/build_foundation.py")
        return 1

    idx = load_traversed()
    con = sqlite3.connect(DB)
    # group by + order by 会让 SQLite 落临时文件，部分环境写不了临时目录会报
    # "unable to open database file"；放内存里算。
    con.execute("pragma temp_store=MEMORY")

    # 分子：已触达字段
    touched: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in idx:
        reg, ds, fld = r.get("region") or "?", r.get("dataset") or "", r.get("field") or ""
        if not fld:
            continue
        touched[(reg, "")].add(fld)
        touched[(reg, ds)].add(fld)

    regions = ([a.region] if a.region
               else [x[0] for x in con.execute(
                   "select distinct region from fields order by region")])

    out = []
    if a.by == "region":
        for reg in regions:
            tot = con.execute(
                "select count(distinct field) from fields where region=? and cov>=?",
                (reg, a.min_cov)).fetchone()[0]
            if not tot:
                continue
            got = len(touched.get((reg, ""), set()))
            out.append({"region": reg, "dataset": "", "total": tot, "touched": got,
                        "pct": got / tot * 100 if tot else 0.0})
    else:
        for reg in regions:
            rows = con.execute(
                "select ds, count(distinct field) from fields "
                "where region=? and cov>=? group by ds order by 2 desc",
                (reg, a.min_cov)).fetchall()
            for ds, tot in rows:
                if not tot:
                    continue
                got = len(touched.get((reg, ds), set()))
                out.append({"region": reg, "dataset": ds, "total": tot, "touched": got,
                            "pct": got / tot * 100 if tot else 0.0})

    out.sort(key=lambda x: (x["region"], -x["total"]))
    if a.json:
        print(json.dumps(out[: a.top], ensure_ascii=False, indent=1))
        return 0

    if a.by == "region":
        print(f"{'区域':<6}{'可用字段':>10}{'已触达':>9}{'覆盖率':>9}   能否下结论")
        for x in out:
            flag = ("可下结论" if x["pct"] >= MIN_COVERAGE_TO_CONCLUDE
                    else f"覆盖不足（<{MIN_COVERAGE_TO_CONCLUDE:.0f}%），禁止说「没信号」")
            print(f"{x['region']:<6}{x['total']:>10}{x['touched']:>9}"
                  f"{x['pct']:>8.2f}%   {flag}")
        tot_all = sum(x["total"] for x in out)
        got_all = sum(x["touched"] for x in out)
        print(f"\n合计 {tot_all} 个可用字段，已触达 {got_all}，"
              f"整体覆盖率 {got_all / tot_all * 100:.2f}%")
    else:
        print(f"{'区域':<6}{'数据集':<34}{'可用':>7}{'已测':>7}{'覆盖':>8}")
        for x in out[: a.top]:
            mark = "" if x["pct"] >= MIN_COVERAGE_TO_CONCLUDE else "  ←不足"
            print(f"{x['region']:<6}{x['dataset'][:33]:<34}{x['total']:>7}"
                  f"{x['touched']:>7}{x['pct']:>7.2f}%{mark}")
        zero = [x for x in out if x["touched"] == 0]
        print(f"\n完全没碰过的数据集 {len(zero)} 个"
              f"（合计 {sum(x['total'] for x in zero)} 个字段）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
