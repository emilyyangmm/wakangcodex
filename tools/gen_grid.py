# -*- coding: utf-8 -*-
"""从字段库自动生成大网格批次（几百~几千条），配合 run_pool.py 打满配额。

设计
    一条 case = 一个字段 × 一个一阶算子 × 一个二阶分组
    全部满足 atom（单数据集）与 PPAC 友好（≤3 字段 / ≤8 算子）

用法
    python tools/gen_grid.py --tag big1 --region USA --max-fields 40 \
        --min-alpha 1 --max-alpha 20 --since 2025-06-01

    # 指定数据集
    python tools/gen_grid.py --tag big2 --datasets risk70,global_seasonal_model --max-fields 30
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "field_meta.sqlite"

BASE = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 8, "neutralization": "STATISTICAL", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}

# 一阶算子：(名字, 表达式模板)
OPS = [
    ("level", "{f}"),
    ("ts_rank22", "ts_rank({f},22)"),
    ("ts_rank66", "ts_rank({f},66)"),
    ("ts_zscore250", "ts_zscore({f},250)"),
]

# 二阶分组
GROUPS = [
    ("ind", "subindustry"),
    ("cap", "densify(bucket(rank(cap),range='0.1,1,0.1'))"),
]


def pick_fields(a) -> list[tuple[str, str]]:
    con = sqlite3.connect(DB)
    where = ["region=?", "type='MATRIX'", "sec_cov>=0.95"]
    args: list = [a.region]
    if a.datasets:
        ds = [x.strip() for x in a.datasets.split(",") if x.strip()]
        where.append("dataset IN (%s)" % ",".join("?" * len(ds)))
        args += ds
    if a.min_alpha is not None:
        where.append("alphas>=?"); args.append(a.min_alpha)
    if a.max_alpha is not None:
        where.append("alphas<=?"); args.append(a.max_alpha)
    if a.max_users is not None:
        where.append("users<=?"); args.append(a.max_users)
    if a.since:
        where.append("created>=?"); args.append(a.since)
    order = {"hot": "alphas DESC, users DESC",
             "cold": "users ASC, alphas ASC",
             "new": "created DESC"}.get(a.order, "alphas DESC, users DESC")
    sql = ("SELECT field, dataset FROM field_meta WHERE " + " AND ".join(where) +
           f" ORDER BY {order} LIMIT ?")
    args.append(a.max_fields)
    rows = con.execute(sql, args).fetchall()
    con.close()
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--region", default="USA")
    ap.add_argument("--datasets", default=None)
    ap.add_argument("--max-fields", type=int, default=40)
    ap.add_argument("--min-alpha", type=int, default=1)
    ap.add_argument("--max-alpha", type=int, default=20)
    ap.add_argument("--max-users", type=int, default=None, help="字段使用者上限；0=只跑没人用过的")
    ap.add_argument("--order", default="hot", choices=["hot", "cold", "new"],
                    help="hot=被挖最多的 / cold=最冷门的（PC 更低）/ new=最新的")
    ap.add_argument("--since", default="2025-06-01")
    ap.add_argument("--neutralization", default="STATISTICAL")
    ap.add_argument("--decay", type=int, default=8)
    ap.add_argument("--universe", default="TOP3000")
    a = ap.parse_args()

    fields = pick_fields(a)
    if not fields:
        print("没有符合条件的字段")
        return 2

    settings = dict(BASE)
    settings.update({"region": a.region, "neutralization": a.neutralization,
                     "decay": a.decay, "universe": a.universe})

    cases, n = [], 0
    for fld, ds in fields:
        for op_name, tmpl in OPS:
            inner = "winsorize(ts_backfill(%s,120),std=4)" % fld
            core = tmpl.format(f=inner) if op_name != "level" else inner
            for g_name, group in GROUPS:
                n += 1
                cases.append({
                    "tag": f"g{n}",
                    "dataset": ds,
                    "fields": [fld],
                    "expr": f"group_rank({core},{group})",
                    "note": f"{ds} · {fld} · {op_name} · {g_name}",
                })

    spec = {
        "tag": a.tag, "research_id": "R20261116_018", "created": "2026-11-16",
        "theme": "pool", "region": a.region, "universe": a.universe, "delay": 1,
        "allow_same_expr": True, "strict_single_dataset": True,
        "settings": settings,
        "fields": [f for f, _ in fields],
        "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.58, "fitness_min": 1.0,
                   "tvr_range": [0.01, 0.70]},
        "stop_rules": ["批量遍历，逐条看 sharpe/fitness，命中再单独查 PC/主题"],
    }
    out = ROOT / "20_batches" / f"{a.tag}.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"written {out}: {len(fields)} 字段 × {len(OPS)} 算子 × {len(GROUPS)} 分组 = {len(cases)} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
