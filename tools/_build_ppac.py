# -*- coding: utf-8 -*-
"""生成 PPAC 通道批次：搜索热度 atom × 风险中性化 × decay。

背景
    该 atom 在 REGULAR 通道 Sharpe 1.99 / 换手 22.3%，但 PC 0.83 挂。
    PPAC 通道不看 PROD_CORRELATION，只看 PPAC 池自相关（<0.5）与 Sharpe>1。
    2025-11 起 PPAC 要求中性化为风险中性化之一，故本批扫 STATISTICAL/CROWDING/FAST。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SETTINGS = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 2, "neutralization": "STATISTICAL", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}

FIELDS = ["search_interest_14d_equity_symbol",
          "search_interest_28d_equity_symbol",
          "search_interest_84d_equity_symbol"]

EXPRS = {
    "14/28": ("x = search_interest_14d_equity_symbol / "
              "(search_interest_28d_equity_symbol + 0.0001); group_rank(x,subindustry)"),
    "14/84": ("x = search_interest_14d_equity_symbol / "
              "(search_interest_84d_equity_symbol + 0.0001); group_rank(x,subindustry)"),
}


def main() -> int:
    cases, i = [], 0
    for name, expr in EXPRS.items():
        for neut in ("STATISTICAL", "CROWDING", "FAST"):
            for dec in (2, 4):
                i += 1
                cases.append({
                    "tag": f"p{i}", "dataset": "stock_search_trends", "fields": FIELDS,
                    "expr": expr, "settings": {"neutralization": neut, "decay": dec},
                    "note": f"{name} · {neut} · decay {dec}",
                })

    spec = {
        "tag": "ppac_trends", "research_id": "R20261116_007", "created": "2026-11-16",
        "theme": "USA/D1 Turnover 15-30%", "region": "USA", "universe": "TOP3000",
        "delay": 1, "allow_same_expr": True, "strict_single_dataset": True,
        "settings": SETTINGS, "fields": FIELDS, "cases": cases,
        "target": {"channel": "PPAC", "sharpe_min": 1.0, "fitness_min": 0.0,
                   "tvr_range": [0.01, 0.70]},
        "stop_rules": ["按 PPAC 口径判：Sharpe>1 + SubU + PPC<0.5 + 主题命中"],
    }
    out = ROOT / "20_batches" / "ppac_trends.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"written {out}，{len(cases)} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
