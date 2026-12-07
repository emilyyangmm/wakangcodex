# -*- coding: utf-8 -*-
"""ra_tune_027 —— 如果压换手救不了 fitness，就换方向：抬 Sharpe / 抬 margin。

数学上的死结（必须先承认）：
    fit = Sharpe × sqrt(ret / turnover)
    如果 ret 与 turnover 同比例下降（这条矿脉的实测就是这样），
    那么 fit ∝ Sharpe，降换手等于直接降 fitness。
    decay 4→15 的实测：tvr −53%、ret −25%、Sharpe −26% ⇒ fit 0.85→0.60。
    **降换手在一条「returns 全靠摩擦」的信号上是负收益操作。**

所以要过 1.0，只能动这三件事里至少一件：
    A. 抬 Sharpe —— 同库加腿（同机制不同切面）、换中性化
    B. 抬 margin —— 换更宽的股票池（大盘股摩擦小，同样的信号拿到更厚的单笔收益）
    C. 同时做 A+B

本批 5 条，每条独立 settings（run_pool 用 --chunk 1 逐条提交，避免 multi-sim
数组共享第一条 settings 的坑）：

| tag | 改什么 | 为什么 |
|---|---|---|
| t28_stat_d6 | 中性化 SUBINDUSTRY → STATISTICAL | E5QdaZEP（已提交那条）就是 STATISTICAL，统计因子中性化通常抬 Sharpe |
| t28_top1000_d6 | universe TOP3000 → TOP1000 | 大盘股摩擦小，margin 应显著变厚 |
| t28_top500_d6 | universe TOP3000 → TOP500 | 更激进，看 margin 天花板在哪 |
| t28_legs2_d6 | 加第 2 腿 tier1_concentration | 同库同机制（集中度 HHI），Sharpe 应升 |
| t28_legs3_d6 | 再加第 3 腿 industry_top_share | 三个 cohort 切面，看边际收益是否递减 |

腿的做法：全部 `group_rank(ts_zscore(...), 波动率十分位) - 0.5`，
量纲统一到 [-0.5, 0.5] 再取均值 —— 不用 `+` 拼不同量纲的算子输出。

统一 decay 6（QUICK 实测最优点），这样与 ra_tune_026 的 FULL 基线可直接比。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "20_batches" / "ra_tune_027.json"

F = "exempt_tier1_top_broker_share_pct"
F2 = "exempt_tier1_broker_concentration_index"
F3 = "exempt_industry_top_broker_share_pct"
VOLGRP = "densify(bucket(rank(ts_std_dev(returns,20)),range='0.1, 1, 0.1'))"


def leg(field: str) -> str:
    """一腿：66 日 zscore → 同波动率组内 rank → 居中到 [-0.5, 0.5]。"""
    return (f"(group_rank(ts_zscore(winsorize(ts_backfill({field},120),std=4),66),{VOLGRP})-0.5)")


SIG = f"group_zscore(ts_zscore(winsorize(ts_backfill({F},120),std=4),66),{VOLGRP})"

BASE = {
    "instrumentType": "EQUITY",
    "region": "USA",
    "universe": "TOP3000",
    "delay": 1,
    "decay": 6,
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
}

CASES = [
    {"tag": "t28_stat_d6", "expr": SIG,
     "settings": {"neutralization": "STATISTICAL"},
     "note": "中性化换 STATISTICAL —— 与基线唯一的差异"},
    {"tag": "t28_top1000_d6", "expr": SIG,
     "settings": {"universe": "TOP1000"},
     "note": "TOP1000：大盘股摩擦小，看 margin 是否变厚"},
    {"tag": "t28_top500_d6", "expr": SIG,
     "settings": {"universe": "TOP500"},
     "note": "TOP500：margin 天花板探底"},
    {"tag": "t28_legs2_d6",
     "expr": f"({leg(F)} + {leg(F2)})/2",
     "note": "两腿：头部份额 + Tier1 集中度（同库 other143、同机制不同切面）"},
    {"tag": "t28_legs3_d6",
     "expr": f"({leg(F)} + {leg(F2)} + {leg(F3)})/3",
     "note": "三腿：再加行业组头部份额，看第三腿是否还有增量"},
]

SPEC = {
    "tag": "ra_tune_027",
    "note": (
        "【换方向：不压换手，改抬 Sharpe / 抬 margin】\n\n"
        "数学死结：fit = Sharpe × sqrt(ret/turnover)。这条矿脉 ret 与 turnover 同比例下降，\n"
        "所以 fit ∝ Sharpe —— 降换手是负收益操作。025 实测印证：\n"
        "| tag | Sh | Fit | tvr | margin |\n"
        "|---|---:|---:|---:|---:|\n"
        "| tvr40_hump | 1.93 | 0.76 | 27.15% | 3.12bp |\n"
        "| tvr40_decay | 1.87 | 0.80 | 23.80% | 3.64bp |\n"
        "| tvr34_hump | 1.74 | 0.70 | 23.93% | 3.19bp |\n"
        "| rank66_hump | 1.34 | 0.46 | 26.27% | 2.38bp |\n"
        "| hump0.02 | 0.01 | 0.00 | 0.68% | 0.79bp |  ← 阈值太大，信号被冻死\n\n"
        "换手压到 24~27% 后 fit 只有 0.70~0.80，还不如手工 decay 6 的 0.90。\n"
        "而且 `ts_target_tvr_hump(target_tvr=0.40)` 实际跑出 27.15%，没达到目标值，\n"
        "说明这个算子在 lambda 范围内把换手压过头 —— 不能用它精确控换手。\n\n"
        "本批三条路：A 抬 Sharpe（STATISTICAL / 同库加腿）、B 抬 margin（缩股票池）。\n"
        "统一 decay 6（QUICK 实测最优点），与 ra_tune_026 的 FULL 基线可比。\n"
        "⚠️ 每条独立 settings，必须用 `--chunk 1` 逐条提交（multi-sim 数组共享第一条 settings）。"
    ),
    "settings": BASE,
    "cases": CASES,
}


def main() -> int:
    OUT.write_text(json.dumps(SPEC, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {OUT}  cases={len(CASES)}")
    for c in CASES:
        diff = {k: v for k, v in (c.get("settings") or {}).items()}
        print(f"  {c['tag']:16s} len={len(c['expr']):4d}  settings差异={diff or '无'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
