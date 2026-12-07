# -*- coding: utf-8 -*-
"""生成 us489_a：predictive_starmine 盈利修正动量（四区共享、USA 零用户）。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

settings = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 4, "neutralization": "STATISTICAL", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}


def leg(f):
    return f"group_rank(winsorize(ts_backfill({f},120),std=4),sector)"


note = """【新矿脉：predictive_starmine 盈利修正动量（四区共享）】

## 1. 为什么换数据集
今天前半段做的 fundamental 4 腿只有 USA+AMR 覆盖，EUR/ASI 全缺 ⇒ 做不成 ARC。
按用户的策略，回测器跑的是「USA 与其他区有交集」的字段，这样信号调好后能拼 RA。
`predictive_starmine` 在回测器的 2,412 字段计划里是 **0 个**（完全没跑过），不撞车。

## 2. 字段筛选（foundation/field_meta.sqlite）
条件：四区（USA/EUR/ASI/GLB）sec_cov ≥ 0.9 + USA users = 0
⇒ **121 个字段**符合。

其中 `mean_estimate_change_pct_*` 系列是分析师一致预期修正的**幅度百分比**，
比 `revision_count`（家数）更干净：不受分析师覆盖数量的规模偏差影响。

| 字段 | USA cov | EURu | ASIu | GLBu |
|---|---:|---:|---:|---:|
| mean_estimate_change_pct_fy1_earnings_14d_5 | 0.99 | 0 | 0 | 0 |
| mean_estimate_change_pct_f12m_ebitda_7d_4 | 0.95 | 0 | 0 | 0 |
| mean_estimate_change_pct_f12m_revenue_30d_5 | 0.99 | 0 | 0 | 0 |

## 3. 经济含义
分析师一致预期修正 = 盈利修正动量。信息沿分析师覆盖网络扩散，
修正有持续性（PEAD 的前置信号），与隔夜反转、动量、价值都不同源 ⇒ PC 有结构性下降空间。

可被反驳的断言：若两个字段的 Sharpe 都 < 1.0，
则该数据集在 USA 没有可用的修正动量信号，关闭 predictive_starmine 方向。

## 4. 用例（USA 单区一阶，decay 4 / STATISTICAL / trunc 0.08）
| tag | 字段 |
|---|---|
| s1_fy1eps14 | mean_estimate_change_pct_fy1_earnings_14d_5 |
| s2_f12mebitda7 | mean_estimate_change_pct_f12m_ebitda_7d_4 |

## 5. 判定
- Sharpe >= 1.58 且 Fit >= 1.0 ⇒ 读 PC；PC < 0.70 直接可交。
- Sharpe 1.0~1.58 ⇒ 加腿/换窗口再调，因为四区共享，做 RA 的潜在收益更大。
- Sharpe < 1.0 ⇒ 关闭 predictive_starmine。

## 6. 否定条件
1. 两条 Sharpe 都 < 1.0 ⇒ 关闭该数据集，不扫其他 119 个字段。
2. 不在同一字段上连续换窗口/分组超过 2 轮。"""

batch = {
    "tag": "us489_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s1_fy1eps14", "expr": leg("mean_estimate_change_pct_fy1_earnings_14d_5")},
        {"tag": "s2_f12mebitda7", "expr": leg("mean_estimate_change_pct_f12m_ebitda_7d_4")},
    ],
}
out = ROOT / "20_batches" / "us489_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  us489_a")
for c in batch["cases"]:
    print(" ", c["tag"], "|", c["expr"])
