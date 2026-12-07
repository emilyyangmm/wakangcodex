# -*- coding: utf-8 -*-
"""atom 批次：用「非常规向量归约」挖没人挖过的轴。

为什么
    USA 有 16,514 个 VECTOR 字段，但绝大多数 alpha 只用 vec_avg（折成均值）。
    vec_stddev = 分歧度、vec_max = 极端值、vec_range = 极差、vec_count = 信息条数，
    这些是不同的经济含义，几乎没有生产 alpha 用 ⇒ PC 预期很低。

约束
    每条只用**一个数据集**（atom），满足金字塔要求。

用法
    python tools/_build_reduce.py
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

# (tag, dataset, 字段, 归约算子, 窗口, 说明)
CASES = [
    ("ap1", "mmp_nlp_sentiment", "mmp_sentiment_positive_score", "vec_stddev", 5,
     "正面情绪的跨文章分歧度（stddev 而非均值）"),
    ("ap2", "mmp_nlp_sentiment", "mmp_reality_score", "vec_range", 5,
     "现实感的极差（max-min），衡量叙事分裂"),
    ("ap3", "mmp_nlp_sentiment", "mmp_topic_excludes_finance", "vec_count", 5,
     "剔除金融话题后的文章条数（信息量）"),
    ("ap4", "news_sentiment_dl", "max_negative_word_sentiment_djnews", "vec_stddev", 5,
     "负面情绪峰值的跨来源分歧度"),
    ("ap5", "news_sentiment_dl", "max_positive_word_sentiment_trna_us", "vec_max", 5,
     "正面情绪峰值（最乐观的那篇）"),
    ("ap6", "news_sentiment_dl", "mean_negative_word_sentiment_trna_us", "vec_range", 5,
     "负面情绪跨来源极差（来源间不一致程度）"),
]


def main() -> int:
    cases = []
    for tag, ds, f, op, win, note in CASES:
        expr = (f"group_rank(ts_delta({op}({f}),{win}),subindustry) "
                f"* power(rank(adv20),0.5)")
        cases.append({"tag": tag, "dataset": ds, "fields": [f], "expr": expr, "note": note})

    spec = {
        "tag": "my_aa", "research_id": "R20261114_016", "created": "2026-11-14",
        "theme": "USA/D1 Turnover 15-30%", "region": "USA", "universe": "TOP3000",
        "delay": 1, "allow_same_expr": True, "settings": BASE,
        "fields": [c[2] for c in CASES], "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.58, "fitness_min": 1.0,
                   "tvr_range": [0.165, 0.30]},
        "stop_rules": [
            "全 <1.0 ⇒ 非常规归约也无信号",
            "任一过线 ⇒ 立刻读 PC（这些字段 u=0，PC 应显著低于 0.7）",
        ],
    }
    out = ROOT / "20_batches" / "my_aa.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written", out)
    for c in cases:
        print(f"  {c['tag']}  {c['dataset']:<22}{c['note'][:40]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
