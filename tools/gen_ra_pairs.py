# -*- coding: utf-8 -*-
"""RA 配对生成器：同一批「USA∩GLB 都免费(alphas=0)」的字段，两边跑同一形状。

背景
    直接做 RA（REGION_AGNOSTIC）会因 PC 太高而废（对方实测）。
    所以策略改成：**先在两地各跑出低 PC 的单地区信号，再组合成 RA。**
    前提：两边必须用**同一字段 + 同一表达式形状**，否则拼不起来。

产出三个文件
    1. `50_delivery/ra_pairs.json`   共享字段清单 + 统一形状（双方对齐用）
    2. `20_batches/<tag>_glb.json`   GLB 侧批次（我跑）
    3. `20_batches/<tag>_usa.json`   USA 侧批次（对方跑）

用法
    python tools/gen_ra_pairs.py --tag ra1 --per-dataset 8 --datasets predictive_starmine,tech_chart_model,other455,fundamental23
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "field_meta.sqlite"

# 统一形状：只保留 PV1 支撑字段做分组 ⇒ 两边都免费
SHAPES = [
    ("level", "{f}", "group_rank({core},subindustry)"),
    ("neg_delta1", "-ts_delta({f},1)", "group_rank({core},subindustry)"),
]

BASE = {
    "instrumentType": "EQUITY", "delay": 1, "decay": 8,
    "neutralization": "STATISTICAL", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "OFF", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}
UNIV = {"USA": "TOP3000", "GLB": "MINVOL1M", "EUR": "TOP2500", "ASI": "MINVOL1M"}


def shared_fields(per_ds: int, datasets: list[str] | None, max_alpha: int = 0,
                  regions: list[str] | None = None) -> list[tuple[str, str]]:
    con = sqlite3.connect(DB)
    # 只要「USA 与该区都存在的字段」；max_alpha=0 表示必须两边都免费
    reg = (regions or ["GLB"])[0]
    alpha_cond = "u.alphas = 0 AND g.alphas = 0" if max_alpha == 0 else f"g.alphas <= {max_alpha}"
    sql = f"""
        SELECT u.dataset, u.field FROM field_meta u
        JOIN field_meta g ON g.field = u.field AND g.region = '{reg}'
        WHERE u.region = 'USA' AND u.type = 'MATRIX' AND g.type = 'MATRIX'
          AND {alpha_cond}
          AND u.sec_cov >= 0.85 AND g.sec_cov >= 0.85
    """
    args: list = []
    if datasets:
        sql += " AND u.dataset IN (%s)" % ",".join("?" * len(datasets))
        args += datasets
    sql += " ORDER BY u.dataset, u.field"
    rows = con.execute(sql, args).fetchall()
    con.close()

    by_ds: dict[str, list[str]] = {}
    for ds, f in rows:
        by_ds.setdefault(ds, []).append(f)
    picked: list[tuple[str, str]] = []
    for ds in sorted(by_ds, key=lambda d: -len(by_ds[d])):
        for f in by_ds[ds][:per_ds]:
            picked.append((ds, f))
    return picked


def build(region: str, tag: str, picked: list[tuple[str, str]]) -> dict:
    settings = dict(BASE)
    settings.update({"region": region, "universe": UNIV[region]})
    cases, n = [], 0
    for ds, f in picked:
        inner = "winsorize(ts_backfill(%s,120),std=4)" % f
        for op_name, tmpl, wrap in SHAPES:
            core = tmpl.format(f=inner)
            n += 1
            cases.append({
                "tag": f"{'g' if region == 'GLB' else 'u'}{n}",
                "dataset": ds, "fields": [f],
                "expr": wrap.format(core=core),
                "note": f"{ds} · {f} · {op_name}",
            })
    return {
        "tag": tag, "research_id": "R20261118_003", "created": "2026-11-18",
        "theme": "RA_pairs", "region": region,
        "universe": settings["universe"], "delay": 1,
        "allow_same_expr": True, "strict_single_dataset": True,
        "free_quota": True, "settings": settings,
        "fields": [f for _, f in picked],
        "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.58, "fitness_min": 1.0,
                   "tvr_range": [0.01, 0.70]},
        "stop_rules": ["两边同字段同形状；各自过线后按字段配对，再组 RA"],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--per-dataset", type=int, default=8)
    ap.add_argument("--datasets", default=None)
    ap.add_argument("--regions", default="GLB,USA")
    ap.add_argument("--max-region-alpha", type=int, default=0, help="该区 alphas 上限；0=必须免费")
    a = ap.parse_args()
    dss = [x.strip() for x in a.datasets.split(",")] if a.datasets else None

    regs = [x.strip() for x in a.regions.split(",") if x.strip()]
    picked = shared_fields(a.per_dataset, dss, a.max_region_alpha, regs)
    if not picked:
        print("没有共享字段")
        return 2

    # 1) 共享清单（双方对齐）
    pairs = {
        "created": "2026-11-18",
        "note": "USA∩GLB 均为 alphas=0 的字段；两边用同一 shape，结果按字段配对后组 RA",
        "shapes": [{"name": n, "template": t} for n, t, _ in SHAPES],
        "fields": [{"dataset": ds, "field": f} for ds, f in picked],
    }
    (ROOT / "50_delivery" / "ra_pairs.json").write_text(
        json.dumps(pairs, ensure_ascii=False, indent=2), encoding="utf-8")

    # 2) 双侧批次
    for region in [x.strip() for x in a.regions.split(",") if x.strip()]:
        suffix = region.lower()
        spec = build(region, f"{a.tag}_{suffix}", picked)
        out = ROOT / "20_batches" / f"{a.tag}_{suffix}.json"
        out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{region}: {len(spec['cases'])} 条 → {out}")

    from collections import Counter
    print(f"共享字段 {len(picked)} 个，数据集分布:", dict(Counter(ds for ds, _ in picked)))
    print("清单 → 50_delivery/ra_pairs.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
