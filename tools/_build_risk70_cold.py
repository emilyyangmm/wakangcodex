# -*- coding: utf-8 -*-
"""生成 risk70 冷门字段的「一阶 × 二阶」遍历批次（28 条）。

背景
    R20261116_001 用了 users 222 / 795 的两个最拥挤字段，得出 "PC 0.85，机制独特
    性已被占满" 的结论 —— 那个结论只覆盖了 D 档，不能代表该数据集。
    本批用 users ≤3 的冷门字段重做遍历。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FIELDS = [
    "management_quality_factor",
    "mid_capitalization_factor",
    "regional_momentum_factor",
    "systematic_risk_beta_factor",
    "market_capitalization_factor",
    "price_momentum_factor_2",
    "specific_risk_uncertainty_value",
]

GROUP_CAP = "densify(bucket(rank(cap),range='0.1,1,0.1'))"

SETTINGS = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 4, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}


def main() -> int:
    cases = []
    n = 0
    for f in FIELDS:
        combos = [
            (f"{f} · 水平 · 行业", f"group_rank({f},subindustry)"),
            (f"{f} · 水平 · 市值桶", f"group_rank({f},{GROUP_CAP})"),
            (f"{f} · ts_rank66 · 行业", f"group_rank(ts_rank({f},66),subindustry)"),
            (f"{f} · ts_rank66 · 市值桶", f"group_rank(ts_rank({f},66),{GROUP_CAP})"),
        ]
        for note, expr in combos:
            n += 1
            cases.append({"tag": f"c{n}", "dataset": "risk70", "fields": [f],
                          "expr": expr, "note": note})

    spec = {
        "tag": "risk70_cold", "research_id": "R20261116_006", "created": "2026-11-16",
        "theme": "USA/D1 Turnover 15-30%", "region": "USA", "universe": "TOP3000",
        "delay": 1, "allow_same_expr": True, "strict_single_dataset": True,
        "settings": SETTINGS, "fields": FIELDS, "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.0, "fitness_min": 0.0,
                   "tvr_range": [0.0, 1.0]},
        "stop_rules": ["按覆盖面评，不看单条"],
    }
    out = ROOT / "20_batches" / "risk70_cold.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"written {out}, {len(cases)} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
