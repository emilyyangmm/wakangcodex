# -*- coding: utf-8 -*-
"""生成「修正腿加厚」批次：用 8 / 12 / 15 个 EPS 修正字段合成，看看 Sharpe 能否到 1.58。

思路
    之前 w2 = 40% 修正(5 字段) + 25% 情绪 + 15% 新闻 + 20% 股息 → 1.33。
    单看修正腿 5 字段只有 0.78，但它权重最高、贡献最大。
    ⇒ 直接把修正腿加厚到 8/12/15 个字段（同族不同期限，天然降噪），
      看能不能不靠 efficiency 家族就过 1.58。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ALL_REV = [
    "avg_estimate_change_pct_quarterly_eps_7d_long",
    "avg_estimate_change_pct_quarterly_eps_7d_medium_3",
    "avg_estimate_change_pct_quarterly_eps_7d_short_3",
    "avg_estimate_change_pct_quarterly_eps_14d_long_3",
    "avg_estimate_change_pct_quarterly_eps_14d_medium",
    "avg_estimate_change_pct_quarterly_eps_14d_short_2",
    "avg_estimate_change_pct_quarterly_eps_30d_long_3",
    "avg_estimate_change_pct_quarterly_eps_30d_medium_2",
    "avg_estimate_change_pct_quarterly_eps_30d_short_3",
    "avg_estimate_change_pct_quarterly_eps_60d_long_2",
    "avg_estimate_change_pct_quarterly_eps_60d_medium",
    "avg_estimate_change_pct_quarterly_eps_60d_short_2",
    "avg_estimate_change_pct_quarterly_eps_90d_long_3",
    "avg_estimate_change_pct_quarterly_eps_90d_short_3",
]

BASE = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 8, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}


def comp(fields: list[str]) -> str:
    parts = " + ".join(f"group_rank(ts_backfill({f},20),subindustry)" for f in fields)
    return f"c = ({parts}) / {len(fields)}; c * power(rank(adv20),0.5)"


def main() -> int:
    cases = [
        {"tag": "x1", "dataset": "analyst_revision_horizons", "fields": ALL_REV[:8],
         "expr": comp(ALL_REV[:8]), "note": "8 字段修正合成"},
        {"tag": "x2", "dataset": "analyst_revision_horizons", "fields": ALL_REV[:12],
         "expr": comp(ALL_REV[:12]), "note": "12 字段修正合成"},
        {"tag": "x3", "dataset": "analyst_revision_horizons", "fields": ALL_REV,
         "expr": comp(ALL_REV), "note": "15 字段修正合成（全量）"},
        {"tag": "x4", "dataset": "analyst_revision_horizons", "fields": ALL_REV,
         "expr": comp(ALL_REV), "settings": {"decay": 4},
         "note": "15 字段 + decay 4（提换手）"},
    ]
    spec = {
        "tag": "my_v", "research_id": "R20261114_011", "created": "2026-11-14",
        "theme": "USA/D1 Turnover 15-30%", "region": "USA", "universe": "TOP3000",
        "delay": 1, "allow_same_expr": True, "settings": BASE,
        "fields": ALL_REV, "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.58, "fitness_min": 1.0,
                   "tvr_range": [0.165, 0.30]},
        "stop_rules": ["15 字段仍 <1.4 ⇒ 修正族天花板已到，纯修正无法独立成立"],
    }
    out = ROOT / "20_batches" / "my_v.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written", out, len(cases), "cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
