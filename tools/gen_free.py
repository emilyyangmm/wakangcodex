# -*- coding: utf-8 -*-
"""生成「Alphas = 0」字段的网格 —— 这些模拟**不占每日 5000 配额**。

平台规则（2026-11-18 公告）
    1. Alpha 只用 `Alphas = 0` 的字段 ⇒ 模拟不占配额
    2. 混入任意 1 个 `Alphas > 0` 字段 ⇒ 占配额
    3. PV1 支撑字段（currency/country/exchange/sector/industry/subindustry/
       market/split/adjfactor）可与 alphas=0 字段同用，仍免费
    4. 并发不变：**8 槽，GLB 每条占 2 槽** ⇒ GLB 最多同时 4 条

本生成器
    - 只挑 `alphas = 0` 的 MATRIX 字段（按数据集均衡，避免挤在一个数据集）
    - 分组只用 PV1 支撑字段（industry / country / sector / subindustry）
    - 因此整批都免费

用法
    python tools/gen_free.py --tag glb0 --region GLB --per-dataset 3 --max-datasets 20
    python tools/gen_free.py --tag usa0 --region USA --per-dataset 3 --max-datasets 20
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
    ("ts_delta1", "ts_delta({f},1)"),
    ("neg_delta1", "-ts_delta({f},1)"),
]
GROUPS = [("ind", "industry"), ("subind", "subindustry")]

BASE = {
    "instrumentType": "EQUITY", "delay": 1, "decay": 8,
    "neutralization": "STATISTICAL", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}
UNIV = {"USA": "TOP3000", "GLB": "TOPDIV3000", "IND": "TOP500",
        "HKG": "TOP800", "ASI": "TOP500", "DEU": "TOP500",
        "GBR": "TOP700", "KOR": "TOP600", "JPN": "TOP500", "CHN": "TOP2000"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--region", default="GLB")
    ap.add_argument("--per-dataset", type=int, default=3)
    ap.add_argument("--max-datasets", type=int, default=20)
    ap.add_argument("--min-cov", type=float, default=0.9)
    ap.add_argument("--datasets", default=None, help="逗号分隔，只跑这些数据集")
    a = ap.parse_args()

    con = sqlite3.connect(DB)
    if a.datasets:
        want = [x.strip() for x in a.datasets.split(",") if x.strip()]
        ds_rows = con.execute("""
            SELECT dataset, COUNT(*) n FROM field_meta
            WHERE region=? AND type='MATRIX' AND sec_cov>=? AND alphas=0
              AND dataset IN (%s)
            GROUP BY dataset ORDER BY n DESC
        """ % ",".join("?" * len(want)),
            tuple([a.region, a.min_cov] + want)).fetchall()
    else:
        ds_rows = con.execute("""
            SELECT dataset, COUNT(*) n FROM field_meta
            WHERE region=? AND type='MATRIX' AND sec_cov>=? AND alphas=0
            GROUP BY dataset ORDER BY n DESC LIMIT ?
        """, (a.region, a.min_cov, a.max_datasets)).fetchall()

    picked: list[tuple[str, str]] = []
    for ds, _n in ds_rows:
        rows = con.execute("""
            SELECT field FROM field_meta
            WHERE region=? AND dataset=? AND type='MATRIX' AND sec_cov>=?
              AND alphas=0
            ORDER BY users ASC, field ASC LIMIT ?
        """, (a.region, ds, a.min_cov, a.per_dataset)).fetchall()
        picked += [(ds, f) for (f,) in rows]
    con.close()

    cases, n = [], 0
    for ds, f in picked:
        inner = "winsorize(ts_backfill(%s,120),std=4)" % f
        for op_name, tmpl in OPS:
            core = tmpl.format(f=inner) if op_name != "level" else inner
            for g_name, g in GROUPS:
                n += 1
                cases.append({
                    "tag": f"z{n}", "dataset": ds, "fields": [f],
                    "expr": f"group_rank({core},{g})",
                    "note": f"{ds} · {f} · {op_name} · {g_name} · a=0",
                })

    settings = dict(BASE)
    settings.update({"region": a.region, "universe": UNIV.get(a.region, "TOP3000")})
    spec = {
        "tag": a.tag, "research_id": "R20261118_002", "created": "2026-11-18",
        "theme": "free_alphas0", "region": a.region,
        "universe": settings["universe"], "delay": 1,
        "allow_same_expr": True, "strict_single_dataset": True,
        "free_quota": True,
        "settings": settings,
        "fields": [f for _, f in picked],
        "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.58, "fitness_min": 1.0,
                   "tvr_range": [0.01, 0.70]},
        "stop_rules": ["alphas=0 字段免费；按 Sharpe≥1.58 且 Fitness≥1.0 筛"],
    }
    out = ROOT / "20_batches" / f"{a.tag}.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"written {out}: {len(ds_rows)} 数据集 × {a.per_dataset} 字段 "
          f"= {len(picked)} 字段 × {len(OPS)} 算子 × {len(GROUPS)} 分组 = {len(cases)} 条")
    print("数据集:", ", ".join(ds for ds, _ in ds_rows[:12]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
