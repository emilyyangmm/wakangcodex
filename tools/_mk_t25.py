# -*- coding: utf-8 -*-
"""ra_tune_025 —— 把 6XMJ8wbE 的 fitness 从 0.85 推过 1.0。

背景（全部是实测，不是猜）：
    6XMJ8wbE   Sh 2.75  Fit 0.85  tvr 64.43%  margin 1.9bp   (decay 4)
    e7avwpEM   Sh 2.65  Fit 0.90  tvr 51.26%                  (decay 6)
    GrmxAa7J   Sh 2.03  Fit 0.81  tvr 30.10%                  (decay 15)

    fit = Sharpe × sqrt(|returns| / max(turnover, 0.125))
    decay 4 → 6 换手砍 20%，Sharpe 只掉 3.6%，fit 升到 0.90 —— 降换手是纯赚。
    decay 6 → 15 换手再砍 41%，但 Sharpe 掉 23%，fit 反而降 —— 说明手工扫 decay
    已经过了拐点，继续拧 decay 是错的方向。

    用 decay 6 那一点反解 returns：0.5126 × (0.90/2.65)² = 0.0591。
    若 hump 能在保住 Sharpe 的前提下压换手：
        tvr 0.42 → fit 0.994（差一点）
        tvr 0.40 → fit 1.019 ✓
        tvr 0.34 → fit 1.105 ✓
    所以目标换手是 0.40 以下，不是 0.46。

本批换的是**工具**不是参数：平台自带三个「目标换手」算子，直接告诉它要多少换手，
由它自己解最优衰减/冻结阈值，比手工一格一格试 decay 稳。
    ts_target_tvr_hump(x, lambda_min=0, lambda_max=1, target_tvr=0.1)
    ts_target_tvr_decay(x, lambda_min=0, lambda_max=1, target_tvr=0.1)
    hump(x, hump=0.01)        —— 变化小于阈值就冻结，直接砍换手

全部单库 other143（只有 exempt_tier1_top_broker_share_pct 一个数据集），
settings 与 6XMJ8wbE 逐键一致（含 decay 4 / SUBINDUSTRY / trunc 0.08 / QUICK），
这样任何差异都只能来自表达式，不会混进设置变化。

判定：
- 任一条 Fit ≥ 1.0 且 Sh ≥ 1.58 且 tvr ≤ 0.46 ⇒ 当天就转 FULL 验证。
- hump 版显著优于 decay 版 ⇒ 后面同族全部用 hump，不再扫 decay。
- 全都没过 1.0 ⇒ 单字段信息量到顶，要么加腿（同库其他清算字段），要么放弃这条。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "20_batches" / "ra_tune_025.json"

F = "exempt_tier1_top_broker_share_pct"
VOLGRP = "densify(bucket(rank(ts_std_dev(returns,20)),range='0.1, 1, 0.1'))"


def core(inner: str) -> str:
    """6XMJ8wbE 的原结构：同波动率组内 zscore。"""
    return f"group_zscore({inner},{VOLGRP})"


ZSCORE = f"ts_zscore(winsorize(ts_backfill({F},120),std=4),66)"
RANK66 = f"ts_rank(winsorize(ts_backfill({F},120),std=4),66)"

SIG = core(ZSCORE)

CASES = [
    {
        "tag": "t25_tvr40_hump",
        "expr": f"ts_target_tvr_hump({SIG},target_tvr=0.40)",
        "note": "目标换手 40%：平台自动解 hump 阈值。首选。",
    },
    {
        "tag": "t25_tvr34_hump",
        "expr": f"ts_target_tvr_hump({SIG},target_tvr=0.34)",
        "note": "目标换手 34%：反解 fit 1.105，留余量。",
    },
    {
        "tag": "t25_tvr40_decay",
        "expr": f"ts_target_tvr_decay({SIG},target_tvr=0.40)",
        "note": "同一目标换手，但用 ts_decay 实现 —— 与 hump 版对照，看哪种保 Sharpe。",
    },
    {
        "tag": "t25_hump02",
        "expr": f"hump({SIG},hump=0.02)",
        "note": "手动冻结阈值 0.02（信号是 zscore 量纲，0.02 约等于 2% 标准差）。",
    },
    {
        "tag": "t25_rank66_hump",
        "expr": f"ts_target_tvr_hump({core(RANK66)},target_tvr=0.40)",
        "note": "内层 ts_zscore → ts_rank（序数化，对极端值不敏感），再叠 40% 目标换手。",
    },
]

SPEC = {
    "tag": "ra_tune_025",
    "note": (
        "【6XMJ8wbE fitness 0.85 → 1.0：换目标换手算子，不手工扫 decay】\n\n"
        "已实测的三个 decay 点（同一表达式、同一设置）：\n"
        "| decay | alpha | Sh | Fit | tvr |\n"
        "|---|---|---:|---:|---:|\n"
        "| 4 | 6XMJ8wbE | 2.75 | 0.85 | 64.43% |\n"
        "| 6 | e7avwpEM | 2.65 | 0.90 | 51.26% |\n"
        "| 15 | GrmxAa7J | 2.03 | 0.81 | 30.10% |\n\n"
        "decay 4→6 是纯赚（换手 −20%、Sharpe −3.6%）；6→15 已过拐点（Sharpe −23%）。\n"
        "用 decay 6 反解 returns = 0.0591，则 fit ≥ 1.0 需要 tvr ≤ 0.40（0.42 只有 0.994）。\n\n"
        "本批换成平台自带的三个目标换手算子，让它自己解最优参数：\n"
        "- `ts_target_tvr_hump(x, target_tvr=T)` —— 自动调 hump 冻结阈值\n"
        "- `ts_target_tvr_decay(x, target_tvr=T)` —— 自动调 ts_decay\n"
        "- `hump(x, hump=0.02)` —— 手动冻结\n\n"
        "单库 other143，settings 与 6XMJ8wbE 逐键一致，差异只能来自表达式。\n"
        "判定：任一条 Fit ≥ 1.0 且 Sh ≥ 1.58 ⇒ 立即转 FULL；hump 明显优于 decay ⇒ 同族后续只用 hump。"
    ),
    "settings": {
        "instrumentType": "EQUITY",
        "region": "USA",
        "universe": "TOP3000",
        "delay": 1,
        "decay": 4,
        "neutralization": "SUBINDUSTRY",
        "truncation": 0.08,
        "pasteurization": "ON",
        "unitHandling": "VERIFY",
        "nanHandling": "ON",
        "maxTrade": "ON",
        "maxPosition": "OFF",
        "language": "FASTEXPR",
        "visualization": False,
        "startDate": "2014-01-01",
        "endDate": "2023-12-31",
        "simulationMode": "QUICK",
    },
    "cases": CASES,
}


def main() -> int:
    OUT.write_text(json.dumps(SPEC, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {OUT}  cases={len(CASES)}")
    for c in CASES:
        print(f"  {c['tag']:20s} len={len(c['expr']):4d}  {c['expr'][:80]}...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
