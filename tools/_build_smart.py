# -*- coding: utf-8 -*-
"""更聪明的字段挑选：排除垃圾字段，只留有经济含义的数值字段。

上一版的问题
    按 "users 最少" 挑，挑到大量标签/日期/代码/股数类字段（如
    principal_component_features_4、number_of_issued_shares_d1），
    它们天然没有横截面预测力，等于白烧模拟。

这一版规则
    1. 只要 MATRIX、覆盖率 >=0.95
    2. 名字排除：label / date / time / id$ / code / flag / name / text / desc
    3. 说明长度 >=60（太短的说明通常是元数据）
    4. 使用人数 3~150（有人验证过可用，但不至于烂大街）
    5. 金字塔倍数 >=1.2
    6. 每个数据集最多取 2 个字段，保证来源分散
    7. 排除已测数据集

用法
    python tools/_build_smart.py --n 10 --skip 0
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "field_meta.sqlite"

TESTED = {
    "ai_equity_alpha", "analyst_revision_horizons", "news_sentiment_dl", "news7",
    "risk62", "option40", "model23", "model227", "model31", "model262", "analyst10",
    "predictive_starmine", "other596", "other580", "other455", "price_signal_dl",
    "nlp_news_scores", "mmp_nlp_sentiment", "techindi_model", "pattern_scores",
    "multifactor_return_pred", "model264", "intraday_pv_feats", "news81",
    "shortinterest29", "expected_move", "stock_search_trends", "insiders4",
    "analyst16", "pv_tech_indicators", "model110", "other176", "analyst15",
    "pv13", "model77", "fnd6", "fnd17", "mdl175",
    "stock_cluster_dl", "analyst_factor_signals", "model37", "analyst_base_ref",
    "finnews_nlp_scores", "news84", "option_chart_model", "analyst_consensus",
    "fundamental69", "news85", "news50", "other685", "twitter_sentiment_l2",
    "dl_volume_pred", "news59", "pv106", "option_horizon_decomp", "pv30", "pv29",
    "ai_news_scores", "macro63", "event_return_model", "multi_source_model",
    "short_interest_pred", "ai_factor_transfer", "us_short_sale", "news46",
    "chart_return_model", "analyst_earnings_ibes", "pv47", "chart_cnn_alpha",
}

JUNK = re.compile(r"(label|_date|_time|_id$|^id_|code|flag|_name|_text|_desc|"
                  r"sedol|ticker|isin|cusip|currency|country|sector_name)", re.I)

BASE = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 8, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}


def candidates(n: int, skip: int):
    con = sqlite3.connect(DB)
    rows = con.execute("""
        SELECT field, dataset, users, alphas, sec_cov, pm, description
        FROM field_meta
        WHERE region='USA' AND type='MATRIX' AND sec_cov>=0.95
          AND users BETWEEN 3 AND 150 AND pm>=1.2
          AND description IS NOT NULL AND length(description)>=60
        ORDER BY pm DESC, users DESC
    """).fetchall()
    con.close()

    picked, per_ds = [], {}
    for f, ds, u, al, cov, pm, desc in rows:
        if ds in TESTED or JUNK.search(f):
            continue
        if per_ds.get(ds, 0) >= 2:
            continue
        per_ds[ds] = per_ds.get(ds, 0) + 1
        picked.append({"field": f, "dataset": ds, "users": u, "pm": pm,
                       "cov": cov, "desc": (desc or "")[:90]})
    return picked[skip: skip + n], len(picked)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--skip", type=int, default=0)
    a = ap.parse_args(argv)

    picked, total = candidates(a.n, a.skip)
    if not picked:
        print(f"没有候选（总可选 {total}）")
        return 0

    cases = [{
        "tag": f"sm{i}",
        "dataset": p["dataset"],
        "fields": [p["field"]],
        "expr": (f"group_rank(ts_delta({p['field']},5),subindustry) "
                 f"* power(rank(adv20),0.5)"),
        "note": f"{p['dataset']} · u={p['users']} pm={p['pm']} · {p['desc'][:50]}",
    } for i, p in enumerate(picked, 1)]

    spec = {
        "tag": f"my_sm{a.skip}", "research_id": "R20261114_019", "created": "2026-11-14",
        "theme": "USA/D1 Turnover 15-30%", "region": "USA", "universe": "TOP3000",
        "delay": 1, "allow_same_expr": True, "settings": BASE,
        "fields": [c["fields"][0] for c in cases], "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.0, "fitness_min": 0.0,
                   "tvr_range": [0.0, 1.0]},
        "stop_rules": ["探针：Sharpe >1.0 记为有信号，下一轮深挖"],
    }
    out = ROOT / "20_batches" / f"my_sm{a.skip}.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"written {out}（候选池 {total} 个字段，本批 {len(cases)}）")
    for c in cases:
        print(f"  {c['tag']:<6}{c['dataset']:<26}{c['fields'][0][:38]:<40}{c['note'][:40]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
