# -*- coding: utf-8 -*-
"""系统扫描：从「2025-06 之后新上架」的数据集里，批量抽代表字段做 atom 探针。

逻辑
    新数据集使用人数低 ⇒ 生产池还没消化 ⇒ PC 天然低。
    每轮取 10 个未测过的数据集，各取 1 个代表字段（MATRIX、覆盖率最高、使用人数最少），
    用统一骨架跑一遍：能过 1.0 的再深挖。

用法
    python tools/_build_sweep.py            # 生成下一批 10 个
    python tools/_build_sweep.py --n 10 --skip 0
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "field_meta.sqlite"

# 已经测过的数据集（避免重复消耗模拟）
TESTED = {
    "ai_equity_alpha", "analyst_revision_horizons", "news_sentiment_dl", "news7",
    "risk62", "option40", "model23", "model227", "model31", "model262", "analyst10",
    "predictive_starmine", "other596", "other580", "other455", "price_signal_dl",
    "nlp_news_scores", "mmp_nlp_sentiment", "techindi_model", "pattern_scores",
    "multifactor_return_pred", "model264", "intraday_pv_feats", "news81",
    "shortinterest29", "expected_move", "stock_search_trends", "insiders4",
    "analyst16", "pv_tech_indicators", "model110", "other176", "analyst15",
    "pv13", "model77", "fnd6", "fnd17", "mdl175", "star_val",
}

BASE = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 8, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}


def candidates(limit: int, skip: int):
    con = sqlite3.connect(DB)
    rows = con.execute("""
        SELECT dataset, MIN(created) born, COUNT(*) n, SUM(users) u
        FROM field_meta
        WHERE region='USA' AND sec_cov>=0.95 AND type='MATRIX'
        GROUP BY dataset HAVING born >= '2025-06-01' AND SUM(users) <= 400
    """).fetchall()
    rows = [r for r in rows if r[0] not in TESTED]
    rows.sort(key=lambda r: (r[3] or 0, r[2]))
    picked = []
    for ds, born, n, u in rows[skip: skip + limit]:
        f = con.execute("""
            SELECT field, type, users FROM field_meta
            WHERE region='USA' AND dataset=? AND type='MATRIX' AND sec_cov>=0.95
            ORDER BY users ASC, sec_cov DESC LIMIT 1
        """, (ds,)).fetchone()
        if f:
            picked.append({"dataset": ds, "field": f[0], "users": f[2], "born": born, "n": n})
    con.close()
    return picked


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--skip", type=int, default=0)
    a = ap.parse_args(argv)

    picked = candidates(a.n, a.skip)
    if not picked:
        print("没有更多候选了")
        return 0

    cases = []
    for i, p in enumerate(picked, 1):
        cases.append({
            "tag": f"sw{i}",
            "dataset": p["dataset"],
            "fields": [p["field"]],
            "expr": (f"group_rank(ts_delta({p['field']},5),subindustry) "
                     f"* power(rank(adv20),0.5)"),
            "note": f"扫描 · {p['dataset']}（{p['n']} 字段 / 合计 u={p['users']} / {p['born']}）",
        })

    spec = {
        "tag": f"my_sw{a.skip}", "research_id": "R20261114_018", "created": "2026-11-14",
        "theme": "USA/D1 Turnover 15-30%", "region": "USA", "universe": "TOP3000",
        "delay": 1, "allow_same_expr": True, "settings": BASE,
        "fields": [c["fields"][0] for c in cases], "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.0, "fitness_min": 0.0,
                   "tvr_range": [0.0, 1.0]},
        "stop_rules": [
            "探针口径：Sharpe > 1.0 才算有信号，其余记死路",
            "有信号的再单独深挖（不在这批里做）",
        ],
    }
    out = ROOT / "20_batches" / f"my_sw{a.skip}.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written", out)
    for c in cases:
        print(f"  {c['tag']:<6}{c['dataset']:<24}{c['fields'][0][:40]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
