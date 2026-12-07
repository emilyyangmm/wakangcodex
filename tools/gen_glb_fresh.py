# -*- coding: utf-8 -*-
"""按数据集均衡挑选「新鲜且冷门」的 GLB 字段，生成网格。

为什么不用 gen_grid 的全局排序
    gen_grid 用 `ORDER BY alphas DESC LIMIT N`，会全挤在单个数据集上。
    这里改成「每个数据集各取 k 个 alpha 数最低的字段」，保证来源分散
    （照 lessons §7.8：新上架 × alpha 数中间才是甜点区）。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "field_meta.sqlite"

OPS = [
    ("level", "{f}"),
    ("ts_rank22", "ts_rank({f},22)"),
    ("ts_rank66", "ts_rank({f},66)"),
    ("ts_delta5", "ts_delta({f},5)"),
]
GROUPS = [
    ("ind", "industry"),
    ("country", "country"),
]

BASE = {
    "instrumentType": "EQUITY", "region": "GLB", "universe": "TOPDIV3000", "delay": 1,
    "decay": 8, "neutralization": "STATISTICAL", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--per-dataset", type=int, default=2)
    ap.add_argument("--max-alpha", type=int, default=30)
    ap.add_argument("--since", default="2025-06-01")
    a = ap.parse_args()

    con = sqlite3.connect(DB)
    ds_rows = con.execute("""
        SELECT dataset FROM field_meta
        WHERE region='GLB' AND type='MATRIX' AND sec_cov>=0.9
        GROUP BY dataset HAVING MIN(created) >= ?
        ORDER BY COUNT(*) DESC
    """, (a.since,)).fetchall()
    picked = []
    for (ds,) in ds_rows:
        rows = con.execute("""
            SELECT field, alphas FROM field_meta
            WHERE region='GLB' AND dataset=? AND type='MATRIX' AND sec_cov>=0.95
              AND alphas <= ?
            ORDER BY alphas ASC, users ASC LIMIT ?
        """, (ds, a.max_alpha, a.per_dataset)).fetchall()
        for f, al in rows:
            picked.append((ds, f, al))
    con.close()

    cases, n = [], 0
    for ds, f, al in picked:
        inner = "winsorize(ts_backfill(%s,120),std=4)" % f
        for op_name, tmpl in OPS:
            core = tmpl.format(f=inner) if op_name != "level" else inner
            for g_name, g in GROUPS:
                n += 1
                cases.append({
                    "tag": f"f{n}", "dataset": ds, "fields": [f],
                    "expr": f"group_rank({core},{g})",
                    "note": f"{ds} · {f} · {op_name} · {g_name} · a={al}",
                })

    spec = {
        "tag": a.tag, "research_id": "R20261118_001", "created": "2026-11-18",
        "theme": "pool", "region": "GLB", "universe": "TOPDIV3000", "delay": 1,
        "allow_same_expr": True, "strict_single_dataset": True,
        "settings": BASE,
        "fields": [f for _, f, _ in picked],
        "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.58, "fitness_min": 1.0,
                   "tvr_range": [0.01, 0.70]},
        "stop_rules": ["按 Sharpe≥1.58 且 Fitness≥1.0 筛；命中后单独查 PC/PPC"],
    }
    out = ROOT / "20_batches" / f"{a.tag}.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"written {out}: {len(picked)} 字段 × {len(OPS)} 算子 × {len(GROUPS)} 分组 = {len(cases)} 条")
    from collections import Counter
    print("数据集分布:", dict(Counter(ds for ds, _, _ in picked)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
