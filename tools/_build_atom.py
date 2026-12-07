# -*- coding: utf-8 -*-
"""生成 atom（单数据集）批次：每个 case 只用**一个数据集**内的多个字段。

为什么要 atom
    金字塔（pyramid）按数据集划分，atom alpha 才能贡献 pyramid 多样性；
    跨数据集的组合不算 atom。

做法
    同一数据集内取多个不同子信号，各自 group_rank(ts_delta(...)) 后等权，
    再乘流动性倾斜。目标是「单数据集 + 过线 + 低 PC」。

用法
    python tools/_build_atom.py
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BASE = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 8, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}

# dataset -> [(field, 窗口, 是否向量)]
ATOMS = {
    "other596": [
        ("oth596_t3pos_median_226", 5, False),
        ("oth596_t3neg_mean_231", 5, False),
        ("oth596_t2pos_max_303", 5, False),
        ("oth596_t3neut_mean_214", 5, False),
        ("oth596_t4dts_gen_393", 5, False),
    ],
    "other580": [
        ("negative_change_count_5d", 20, False),
        ("change_sqrt_weighted_count", 20, False),
        ("negative_percent_change_count_5d", 20, False),
        ("negative_change_count_60d", 20, False),
        ("negative_holding_change_log_weighted_count", 20, False),
    ],
    "news_sentiment_dl": [
        ("mean_negative_word_sentiment_trna_us", 5, True),
        ("max_negative_word_sentiment_djnews", 5, True),
        ("max_positive_word_sentiment_trna_us", 5, True),
        ("min_positive_word_sentiment_inferess", 5, True),
        ("negative_word_sentiment_entropy_djnews", 5, True),
    ],
    "risk62": [
        ("specific_return_factor_component", 20, False),
        ("dividend_price_ratio_value", 20, False),
        ("industry_beta_constrained", 20, False),
        ("earnings_per_share_to_price_ratio", 20, False),
        ("debt_to_equity_ratio_4", 20, False),
    ],
    "option40": [
        ("call_option_volatility_exposure_30d", 5, False),
        ("put_option_delta_convexity_122d", 5, False),
        ("call_option_price_sensitivity_60d", 5, False),
        ("call_option_time_decay_30d", 5, False),
    ],
    "analyst_revision_horizons": [
        ("avg_estimate_change_pct_quarterly_eps_7d_long", 20, False),
        ("avg_estimate_change_pct_quarterly_eps_14d_long_3", 20, False),
        ("avg_estimate_change_pct_quarterly_eps_30d_long_3", 20, False),
        ("avg_estimate_change_pct_quarterly_eps_60d_long_2", 20, False),
        ("avg_estimate_change_pct_quarterly_eps_90d_short_3", 20, False),
        ("avg_estimate_change_pct_quarterly_eps_14d_short_2", 20, False),
    ],
}


def leg(f: str, win: int, is_vec: bool) -> str:
    inner = f"vec_avg({f})" if is_vec else f
    return f"group_rank(ts_delta({inner},{win}),subindustry)"


def build(legs) -> str:
    parts = " + ".join(leg(f, w, v) for f, w, v in legs)
    return f"x = ({parts}) / {len(legs)}; x * power(rank(adv20),0.5)"


def main() -> int:
    cases = []
    for i, (ds, legs) in enumerate(ATOMS.items(), 1):
        cases.append({
            "tag": f"at{i}",
            "dataset": ds,
            "fields": [f for f, _, _ in legs],
            "expr": build(legs),
            "note": f"atom · 单数据集 {ds} · {len(legs)} 字段内部合成",
        })
    spec = {
        "tag": "my_z", "research_id": "R20261114_015", "created": "2026-11-14",
        "theme": "USA/D1 Turnover 15-30%", "region": "USA", "universe": "TOP3000",
        "delay": 1, "allow_same_expr": True, "settings": BASE,
        "fields": [f for legs in ATOMS.values() for f, _, _ in legs],
        "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.58, "fitness_min": 1.0,
                   "tvr_range": [0.165, 0.30]},
        "stop_rules": [
            "全 <1.4 ⇒ 这些数据集的 atom 上限已到",
            "任一过线 ⇒ 立刻读 PC（低 PC 是本次目标）",
        ],
    }
    out = ROOT / "20_batches" / "my_z.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written", out)
    for c in cases:
        print(f"  {c['tag']}  {c['dataset']:<26}{len(c['fields'])} 字段")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
