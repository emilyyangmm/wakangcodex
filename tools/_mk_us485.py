# -*- coding: utf-8 -*-
"""生成 us485_a：AMR 区探针（无人挖区，4 腿全覆盖）。

背景：4 腿里 3 腿只有 USA+AMR 有数据，EUR/ASI 全缺 => region=ALL 的 ARC 做不成 4 腿。
但 AMR 区 4 腿覆盖率 0.96，用户数 0~1，是块没人碰的地方。
"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

c = BrainClient(); c.login()
d = c.get_alpha_details("E5QdaZEP")   # USA 全 PASS 最优版
base = d["regular"]["code"]
st = dict(d["settings"])
KEYS = ["instrumentType", "region", "universe", "delay", "decay", "neutralization",
        "truncation", "pasteurization", "unitHandling", "nanHandling", "maxTrade",
        "maxPosition", "language", "visualization", "startDate", "endDate", "simulationMode"]
settings = {k: st[k] for k in KEYS}
print("USA base:", settings["region"], settings["universe"], settings["decay"], settings["truncation"])

note = """【AMR 区探针：4 腿唯一能跨区的区域】

## 1. 为什么 4 腿 ARC 做不成
| 字段 | USA | AMR | EUR | ASI | CHN | HKG | KOR |
|---|---|---|---|---|---|---|---|
| current_ratio_score | cov .91 | cov .96 | **缺** | **缺** | **缺** | **缺** | **缺** |
| credit_risk_trend | cov .91 | cov .96 | **缺** | **缺** | **缺** | **缺** | **缺** |
| analyst_sentiment_trend | cov .91 | cov .96 | **缺** | **缺** | **缺** | **缺** | **缺** |
| operating_cashflow_stability_factor_4 | cov .90 | cov .98 | cov .86 | cov 1.0 | cov .98 | cov .92 | cov 1.0 |

3 条腿只在 USA + AMR 有数据。region=ALL 的父节点会因 EUR/ASI 缺字段而崩
=> **4 腿 ARC 不可行**。

## 2. 但 AMR 是块没人挖的地方
| 字段 | AMR users | AMR alphas |
|---|---:|---:|
| current_ratio_score | 0 | 0 |
| credit_risk_trend | 1 | 1 |
| analyst_sentiment_trend | 0 | 0 |
| operating_cashflow_stability_factor_4 | 0 | 0 |

USA 侧 analyst_sentiment_trend 有 3 用户 / 5 alpha，是 PC 拥挤的来源之一。
AMR 侧几乎全空 => **PC 天然低**。这正是 ra19_a 说的 ARC 真正赌点：
不是「RA 免 PC」，而是「换到没人挖的地区，PC 本来就低」。

## 3. 风险（ra19_a 的教训）
ra19_a 用 `operating_cashflow_stability_factor` + ts_delta 跑 ARC，实测
EUR 0.24 / USA 3.91 / ASI 0.55 —— **跨区有数据 ≠ 跨区有效**。

但那是 ts_delta 事件型形态（已知 2023 毒药）。本次是纯水平 + 0.3×z22 混合形态，
跨区表现可能不同。

可被反驳的断言：若 AMR 的 Sharpe < 1.0，则这批基本面字段只在美股有效，
AMR/ARC 方向关闭，不再试其他区。

## 4. 用例（AMR 只认 TOP600，TOP1200/TOP500 都报 400）
| tag | universe | decay | 说明 |
|---|---|---|---|
| s21_top600 | TOP600 | 4 | 沿用 USA 最优参数 |
| s22_top600_d8 | TOP600 | 8 | 平滑版对照 |

## 5. 判定
- Sharpe >= 1.58 且 Fit >= 1.0 => 读 PC；AMR 若 PC < 0.5，就是一条全新的低相关 alpha。
- Sharpe < 1.0 => AMR 无效，关闭跨区方向。
- universe 报错 => 换下一个档位。

## 6. 否定条件
1. 两个 universe 都 400 报错 => AMR 不可用，关闭。
2. Sharpe < 1.0 => 关闭，不再试 EUR/ASI/KOR 等其他区。
3. 不在 AMR 上连续换 universe 超过 3 档。"""

batch = {
    "tag": "us485_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s21_top600", "expr": base,
         "settings": {"region": "AMR", "universe": "TOP600"}},
        {"tag": "s22_top600_d8", "expr": base,
         "settings": {"region": "AMR", "universe": "TOP600", "decay": 8}},
    ],
}
out = ROOT / "20_batches" / "us485_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  AMR TOP600 | AMR TOP1200")
