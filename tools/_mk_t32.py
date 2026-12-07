# -*- coding: utf-8 -*-
"""ra_tune_032 —— 给 9qlnn9Qo 留 PC 余量。

为什么还要加第 7 腿
    9qlnn9Qo 已经全项 PASS，但 **PC 0.6881 / 0.70，余量只有 0.012**。
    平台的 PC 是按「与生产池全部 alpha 的相关性」算的，别人提交新 alpha 会推高这个值，
    0.012 的余量经不起一次池子更新。所以要么不加、直接交；要么做出 0.65 以下的备选。

    6 腿实测已经把 PC 从 0.7537 压到 0.6881（降 0.066），远超「每腿 −0.026」的线性预估，
    说明**加机制无关的腿是非线性收益**。第 7 腿值得再试一次。

第 7 腿选什么（都是 other143，但 cohort 不同 ⇒ 与现有 6 腿的相关性不同）
    t32_7a  行业组头部份额 `exempt_industry_top_broker_share_pct`
            现有第 6 腿是 Tier1 组，换成行业组 = 同一数据集内另一个 cohort，相关性较低。
    t32_7b  GBDA 组集中度 `exempt_gbda_broker_concentration_index`
            HHI 指标而非头部份额，且 cohort 是 Global Broker Dealers，机制再错开一层。

两条共用同一套 settings（decay 4 / STATISTICAL / trunc 0.04 / TOP3000），
可以放进同一个 multi-sim 数组，一次只占 2 槽。

判定：
- 任一 Fit ≥1.0、Sh ≥1.58、PC ≤0.66 ⇒ 就用它交，比 9qlnn9Qo 安全。
- Fit 掉破 1.0 ⇒ 6 腿已经是甜点，直接交 9qlnn9Qo，不再加腿。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "20_batches" / "ra_tune_032.json"

# 6 腿（与 9qlnn9Qo 完全一致）
LEGS6 = [
    ("a", "retained_earnings_3", 1.0, False),
    ("b", "mean_estimate_fxadj_revenue_annual12_tribes", 1.0, True),
    ("c", "analyst_coverage_depth", 0.5, False),
    ("d", "cashflow_stability_score", 0.5, False),
    ("e", "business_model_volatility_metric", 0.5, False),
    ("f", "exempt_tier1_top_broker_share_pct", 0.5, False),
]


def build(extra: tuple[str, str] | None) -> str:
    legs = list(LEGS6)
    defs = []
    for var, field, _, is_vec in legs:
        core = f"vec_avg({field})" if is_vec else field
        defs.append(f"{var}=winsorize(ts_backfill({core},120),std=4);")
    if extra:
        var, field = extra
        legs.append((var, field, 0.5, False))
        defs.append(f"{var}=winsorize(ts_backfill({field},120),std=4);")
    parts = []
    for var, _, w, _ in legs:
        one = f"(group_rank({var},subindustry)+0.3*group_rank(ts_delta({var},22),subindustry))"
        parts.append(one if w == 1.0 else f"{w}*{one}")
    return "".join(defs) + " + ".join(parts)


CASES = [
    {"tag": "t32_7a", "expr": build(("g", "exempt_industry_top_broker_share_pct")),
     "note": "7 腿：+行业组头部份额（同库换 cohort）"},
    {"tag": "t32_7b", "expr": build(("h", "exempt_gbda_broker_concentration_index")),
     "note": "7 腿：+GBDA 组集中度 HHI（换指标类型 + 换 cohort）"},
]

SPEC = {
    "tag": "ra_tune_032",
    "note": (
        "【给 9qlnn9Qo 留 PC 余量】\n\n"
        "9qlnn9Qo 全项 PASS，但 **PC 0.6881 / 0.70，余量只有 0.012**。\n"
        "PC 是按「与生产池全部 alpha 的相关性」算的，池子更新会推高它，0.012 经不起波动。\n\n"
        "6 腿实测把 PC 从 0.7537 压到 0.6881（降 0.066），远超「每腿 −0.026」的线性预估\n"
        "⇒ 加机制无关的腿是**非线性收益**，第 7 腿值得再试。\n\n"
        "两条都是 other143，但换 cohort：\n"
        "t32_7a 行业组头部份额（现有第 6 腿是 Tier1 组）\n"
        "t32_7b GBDA 组集中度 HHI（换指标类型 + 换 cohort，错开更远）\n\n"
        "判定：任一 Fit ≥1.0、Sh ≥1.58、PC ≤0.66 ⇒ 用它交，比 9qlnn9Qo 安全；"
        "Fit 掉破 1.0 ⇒ 6 腿就是甜点，直接交 9qlnn9Qo。"
    ),
    "settings": {
        "instrumentType": "EQUITY",
        "region": "USA",
        "universe": "TOP3000",
        "delay": 1,
        "decay": 4,
        "neutralization": "STATISTICAL",
        "truncation": 0.04,
        "pasteurization": "ON",
        "unitHandling": "VERIFY",
        "nanHandling": "ON",
        "maxTrade": "ON",
        "maxPosition": "OFF",
        "language": "FASTEXPR",
        "visualization": False,
        "startDate": "2014-01-01",
        "endDate": "2023-12-31",
        "simulationMode": "FULL",
    },
    "cases": CASES,
}


def main() -> int:
    OUT.write_text(json.dumps(SPEC, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {OUT}  cases={len(CASES)}")
    for c in CASES:
        print(f"  {c['tag']:10s} len={len(c['expr']):4d} {'OK' if len(c['expr']) <= 1024 else '超长'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
