# -*- coding: utf-8 -*-
"""生成「宽合成」批次：用多个低使用率数据集的字段拼一条低 PC 的 alpha。

思路
    单腿（低使用率字段）Sharpe 只有 0.5~0.8，但组合起来可以到 1.5 左右；
    关键是这些字段在生产池里几乎没人用 ⇒ PC 天然低。
    目标不是最高 Sharpe，而是「过线 + PC 低」。

用法
    python tools/_build_wide.py
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (数据集, 字段, 用几天的变化) —— 尽量每个数据集只取一条，保证来源分散
LEGS = [
    ("other596", "oth596_t3pos_median_226", 5),
    ("other580", "negative_change_count_5d", 20),
    ("other455", "oth455_relation_n2v_p10_q200_w1_pca_fact1_value", 5),
    ("price_signal_dl", "raw_trend_indicator_6", 5),
    ("nlp_news_scores", "negative_sentiment_average_4", 5),
    ("news_sentiment_dl", "mean_negative_word_sentiment_trna_us", 5),
    ("risk62", "dividend_price_ratio_value", 20),
    ("news7", "news_item_count_300_fast_d1", 5),
    ("risk62b", "specific_return_factor_component", 20),
]

BASE = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 8, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}


def leg_expr(field: str, win: int) -> str:
    # 向量字段要先用 vec_avg 折叠
    inner = f"vec_avg({field})" if field in VECTOR_FIELDS else field
    return f"group_rank(ts_delta({inner},{win}),subindustry)"


VECTOR_FIELDS = {"mean_negative_word_sentiment_trna_us"}


def build(legs) -> str:
    parts = " + ".join(leg_expr(f, w) for _, f, w in legs)
    return (f"x = ({parts}) / {len(legs)}; "
            f"x * power(rank(adv20),0.5)")


def main() -> int:
    cases = [
        {"tag": "aa1", "dataset": None, "fields": [f for _, f, _ in LEGS[:6]],
         "expr": build(LEGS[:6]), "note": "6 腿宽合成（6 个不同数据集）"},
        {"tag": "aa2", "dataset": None, "fields": [f for _, f, _ in LEGS],
         "expr": build(LEGS), "note": "9 腿宽合成"},
        {"tag": "aa3", "dataset": None, "fields": [f for _, f, _ in LEGS],
         "expr": build(LEGS), "settings": {"decay": 4},
         "note": "9 腿 + decay 4（提换手到主题区间）"},
    ]
    spec = {
        "tag": "my_y", "research_id": "R20261114_014", "created": "2026-11-14",
        "theme": "USA/D1 Turnover 15-30%", "region": "USA", "universe": "TOP3000",
        "delay": 1, "allow_same_expr": True, "settings": BASE,
        "fields": [f for _, f, _ in LEGS], "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.58, "fitness_min": 1.0,
                   "tvr_range": [0.165, 0.30]},
        "stop_rules": [
            "9 腿仍 <1.4 ⇒ 低使用率字段的合成上限到了",
            "任一条过线 ⇒ 立刻读 PC，低 PC 是本次唯一目标",
        ],
    }
    out = ROOT / "20_batches" / "my_y.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written", out)
    for c in cases:
        print(f"  {c['tag']}: {len(c['fields'])} legs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
