# -*- coding: utf-8 -*-
"""ra_tune_026 —— FULL 验证：6XMJ8wbE 的 fitness 在真实模式下到底是多少。

为什么要先做这一步（而不是继续在 QUICK 上调）：
    同一条表达式 `group_zscore(ts_zscore(...))` 在 decay 15 下有 QUICK 与 FULL 两个读数：
        QUICK  GrmxAa7J  Sh 2.03  Fit 0.81  tvr 30.10%
        FULL   XgaeEEY1  Sh 1.51  Fit 0.60  tvr 22.74%
    FULL 的 Sharpe 比 QUICK 低 26%，换手低 24%，returns 也同比低 25%。
    ⇒ **QUICK 会系统性高估这条矿脉**，用 QUICK 的 0.85 去判断「离 1.0 还差多少」是错的。

    若 decay 4 也按同比例折算，6XMJ8wbE 在 FULL 下大约是
        Sh ≈ 2.05 / tvr ≈ 0.49 / ret ≈ 0.046  ⇒  fit ≈ 0.63
    这个数字必须实测，它决定这条矿脉是「差一点」还是「差一半」。

本批全 FULL、全 decay 4、全单库 other143，只动表达式：
    t27_base_d4   原表达式            → 真实基线
    t27_tvr51     target 0.51         → 复现 QUICK 里 decay 6 的换手（51.26%）
    t27_tvr60     target 0.60
    t27_tvr70     target 0.70
    t27_hump60    target 0.60，用 hump 实现（对照 decay 实现）

为什么用 ts_target_tvr_decay 而不是直接改 settings.decay：
    一个批次只有一套 settings，改 decay 就得另开一批。用算子把「目标换手」写进表达式，
    5 个换手点能挤在同一批里跑，而且 FULL/QUICK 完全可比。

判定：
- 基线 fit ≥ 0.85 ⇒ QUICK 没虚高，按 025 的结论继续找最优点。
- 基线 fit 0.60~0.75 ⇒ 这条的天花板在 0.7 附近，fit 1.0 靠降换手到不了，
  必须换路子（同库加腿抬 Sharpe，或换中性化/分组）。
- 全部 ≤ 0.7 ⇒ 关闭 fitness 方向，这条只作为「高 Sharpe 薄 margin」的备选，不追。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "20_batches" / "ra_tune_026.json"

F = "exempt_tier1_top_broker_share_pct"
VOLGRP = "densify(bucket(rank(ts_std_dev(returns,20)),range='0.1, 1, 0.1'))"
SIG = (f"group_zscore(ts_zscore(winsorize(ts_backfill({F},120),std=4),66),{VOLGRP})")

CASES = [
    {"tag": "t27_base_d4", "expr": SIG,
     "note": "原表达式 decay 4，FULL 基线 —— 用来量 QUICK 高估了多少"},
    {"tag": "t27_tvr51", "expr": f"ts_target_tvr_decay({SIG},target_tvr=0.51)",
     "note": "目标 51%：等价于 QUICK 里 decay 6 的换手，看 FULL 下 fit 能否过 0.9"},
    {"tag": "t27_tvr60", "expr": f"ts_target_tvr_decay({SIG},target_tvr=0.60)",
     "note": "目标 60%：更靠近原始换手，保 Sharpe"},
    {"tag": "t27_tvr70", "expr": f"ts_target_tvr_decay({SIG},target_tvr=0.70)",
     "note": "目标 70%：几乎不压换手，只做微调"},
    {"tag": "t27_hump60", "expr": f"ts_target_tvr_hump({SIG},target_tvr=0.60)",
     "note": "目标 60% 用 hump 实现，与 tvr60 对照哪种保 Sharpe"},
]

SPEC = {
    "tag": "ra_tune_026",
    "note": (
        "【FULL 验证：6XMJ8wbE 的真实 fitness 是多少】\n\n"
        "同表达式 decay 15 的两个读数（QUICK vs FULL）：\n"
        "| 模式 | alpha | Sh | Fit | tvr |\n"
        "|---|---|---:|---:|---:|\n"
        "| QUICK | GrmxAa7J | 2.03 | 0.81 | 30.10% |\n"
        "| FULL | XgaeEEY1 | 1.51 | 0.60 | 22.74% |\n\n"
        "QUICK 系统性高估 Sharpe 26%、换手 24%。按同比例折算 decay 4 的原表达式，"
        "FULL 下约 Sh 2.05 / tvr 0.49 / ret 0.046 ⇒ **fit ≈ 0.63**，不是 0.85。\n"
        "所以 025 在 QUICK 上调到 0.90 是虚的，必须在 FULL 上重做一遍。\n\n"
        "本批 5 条全 FULL、全 decay 4、全单库 other143，只动表达式。\n"
        "用 `ts_target_tvr_decay(SIG, target_tvr=T)` 把 4 个换手点挤进同一批，"
        "省掉「改 settings.decay 就得另开一批」的麻烦，且 FULL/QUICK 完全可比。\n\n"
        "判定：基线 ≥0.85 继续调；0.60~0.75 则 fit 1.0 靠降换手到不了，要换路子；"
        "全部 ≤0.7 就关闭 fitness 方向。"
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
        "simulationMode": "FULL",
    },
    "cases": CASES,
}


def main() -> int:
    OUT.write_text(json.dumps(SPEC, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {OUT}  cases={len(CASES)}")
    for c in CASES:
        print(f"  {c['tag']:14s} len={len(c['expr']):4d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
