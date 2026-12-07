# -*- coding: utf-8 -*-
"""ra_tune_029 —— 给 LLKQdd82 加腿压 PC。

为什么是加腿而不是别的
    LLKQdd82 现在只剩三项 PENDING（SELF_CORRELATION / DATA_DIVERSITY / PROD_CORRELATION），
    硬指标全过：
        Sh 1.73 / Fit 1.07 / tvr 6.33% / ret 4.76% / margin 15.03bp
        LOW_SHARPE PASS / LOW_FITNESS PASS / LOW_SUB_UNIVERSE PASS 0.89>0.75
        IS_LADDER PASS 2.14>2.02 / CLUSTER_TEST WARNING 0.90
    同族实测：4 腿 PC 0.7793 → 5 腿 PC 0.7537（`d5aG0JN2`，仍超 0.70 线）。
    ⇒ **每加一腿 PC 约降 0.026**，要进 0.70 需要 6~7 腿。

为什么第 6 腿选 other143 的清算字段
    现有 5 腿全是基本面 / 分析师 / MODEL，收益流高度重叠，这正是 PC 降不下去的原因。
    `exempt_tier1_top_broker_share_pct`（other143，清算会员集中度）与它们机制完全无关，
    且全平台只有 15 个用户、16 条 alpha —— 收益流没人重叠，是最干净的稀释腿。
    它自己单独跑 fit 只有 0.55，所以权重给 0.5，只当稀释剂不当主力。

为什么能用赋值把表达式压短
    LLKQdd82 原式 1012 字符，已贴住 1024 上限，加腿必超。
    FASTEXPR 支持 `a = ...;` 局部变量（`20_batches/acc_72.json` 等历史批次已跑通），
    把 `winsorize(ts_backfill(F,120),std=4)` 提成变量后每腿从 ~190 字符降到 ~85。

两条设计
    t29_6legs    6 腿，分组参数直接写 subindustry（对照组，确定能跑）
    t29_6legs_g  6 腿，分组提成变量 g（验证 `g = subindustry;` 是否被接受，
                 跑通就能上 8 腿，进一步压 PC）

判定：
- 6 腿 Fit 仍 ≥1.0 且 Sh ≥1.58 ⇒ 立刻读 PC。PC < 0.70 就交。
- PC 仍 0.72~0.75 ⇒ 按每腿 −0.026 推，需要 8 腿，等 t29_6legs_g 确认语法后上。
- Fit 掉到 1.0 以下 ⇒ 加腿在稀释收益，这条路封。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "20_batches" / "ra_tune_029.json"

# 5 条原有腿（与 LLKQdd82 完全一致，只把 winsorize 提成变量）
LEGS = [
    ("a", "retained_earnings_3", 1.0, False),
    ("b", "mean_estimate_fxadj_revenue_annual12_tribes", 1.0, True),
    ("c", "analyst_coverage_depth", 0.5, False),
    ("d", "cashflow_stability_score", 0.5, False),
    ("e", "business_model_volatility_metric", 0.5, False),
    # 第 6 腿：other143 清算集中度，纯稀释用
    ("f", "exempt_tier1_top_broker_share_pct", 0.5, False),
]

DEFS = []
for var, field, _, is_vec in LEGS:
    core = f"vec_avg({field})" if is_vec else field
    DEFS.append(f"{var}=winsorize(ts_backfill({core},120),std=4);")


def body(grp: str) -> str:
    """拼 6 腿：每腿 = 水平 + 0.3×22 日差分，权重乘在外层。"""
    parts = []
    for var, _, w, _ in LEGS:
        one = f"(group_rank({var},{grp})+0.3*group_rank(ts_delta({var},22),{grp}))"
        parts.append(one if w == 1.0 else f"{w}*{one}")
    return " + ".join(parts)


E_DIRECT = "".join(DEFS) + body("subindustry")
E_VARGRP = "".join(DEFS) + "g=subindustry;" + body("g")

CASES = [
    {"tag": "t29_6legs", "expr": E_DIRECT,
     "note": "6 腿，分组写死 subindustry —— 对照组"},
    {"tag": "t29_6legs_g", "expr": E_VARGRP,
     "note": "6 腿，分组提成变量 g —— 验证 g=subindustry 语法，跑通即可上 8 腿"},
]

SPEC = {
    "tag": "ra_tune_029",
    "note": (
        "【给 LLKQdd82 加腿压 PC】\n\n"
        "LLKQdd82 硬指标全过，只剩三项 PENDING：\n"
        "Sh 1.73 / Fit 1.07 / tvr 6.33% / ret 4.76% / **margin 15.03bp**\n"
        "LOW_SHARPE PASS / LOW_FITNESS PASS / LOW_SUB_UNIVERSE PASS 0.89>0.75 / "
        "IS_LADDER PASS 2.14>2.02 / CLUSTER_TEST WARNING 0.90\n\n"
        "**PC 是唯一真实风险**：同族 d5aG0JN2（5 腿 sector）PC 0.7537 超线，"
        "而 4 腿是 0.7793 ⇒ 每加一腿 PC 约降 0.026，进 0.70 需要 6~7 腿。\n\n"
        "第 6 腿选 `exempt_tier1_top_broker_share_pct`（other143，清算会员集中度）：\n"
        "现有 5 腿全是基本面/分析师/MODEL，收益流重叠严重，这正是 PC 高的原因；\n"
        "清算数据与它们机制无关，全平台仅 15 用户 16 条 alpha，收益流没人重叠。\n"
        "它自己跑 fit 只有 0.55，所以权重 0.5，只当稀释剂。\n\n"
        "原式 1012 字符已贴 1024 上限，用 `a=...;` 局部变量压缩每腿（acc_72 等批次已跑通）。\n"
        "t29_6legs_g 顺带验证 `g=subindustry;` 语法，跑通就能上 8 腿。\n\n"
        "判定：Fit ≥1.0 且 Sh ≥1.58 ⇒ 立刻读 PC；PC 仍 0.72~0.75 ⇒ 推到 8 腿；"
        "Fit 掉破 1.0 ⇒ 加腿在稀释收益，此路封。"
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
        flag = "OK " if len(c["expr"]) <= 1024 else "超长"
        print(f"  {c['tag']:14s} len={len(c['expr']):4d} {flag}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
