# -*- coding: utf-8 -*-
"""生成 us479_a：78YP86p1 第五轮 —— 纯水平信号 + 季度差分。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

c = BrainClient(); c.login()
d = c.get_alpha_details("78YP86p1")
base = d["regular"]["code"]
st = dict(d["settings"])
KEYS = ["instrumentType", "region", "universe", "delay", "decay", "neutralization",
        "truncation", "pasteurization", "unitHandling", "nanHandling", "maxTrade",
        "maxPosition", "language", "visualization", "startDate", "endDate", "simulationMode"]
settings = {k: st[k] for k in KEYS}
settings["decay"] = 14

# s9: 去掉 ts_delta，纯水平
s9 = base.replace("group_rank(ts_delta(", "group_rank(")
s9 = s9.replace(",3),sector)", ",sector)")
assert s9.count("ts_delta(") == 0, s9.count("ts_delta(")
assert s9.count("group_rank(") == 4

# s10: ts_delta 3 -> 66（季度差分）
s10 = base.replace(",3),sector)", ",66),sector)")
assert s10.count(",66),sector)") == 4

note = """【78YP86p1 第五轮：纯水平信号 + 季度差分】

## 1. 前四轮：2Y 天花板 1.47，调参全部封死
| 结构 | Sh | Fit | Tvr | 2Y | sub | PC |
|---|---:|---:|---:|---:|---:|---:|
| decay6 基线 | 3.06 | 2.02 | 19.8% | 1.28 | 1.45 | 0.6937 |
| **decay14 0mPJ981G** | 3.06 | 2.58 | 12.5% | **1.45** | 1.32 | **0.6955 PASS** |
| decay20 | 3.02 | 2.55 | 10.3% | 1.47 | 1.27 | - |
| zscore66 | 2.45 | 1.76 | 7.5% | 1.17 | PASS | - |
| delta10 | 2.63 | 1.80 | 15.3% | 1.29 | 1.03 | 0.7802 FAIL |
| SUBINDUSTRY | 2.10 | 1.95 | 11.4% | 0.78 | PASS | - |
| INDUSTRY | 1.89 | 1.81 | 11.3% | 0.52 | PASS | - |
| 第4腿 _2 | 2.97 | 2.41 | 12.0% | 1.13 | 1.15 | - |
| 加第5腿 | 2.88 | 2.36 | 11.5% | 1.25 | PASS | - |

## 2. 新发现的逻辑漏洞
这 4 个字段都是**季度更新的基本面数据**（流动比率、信用风险、分析师情绪、现金流稳定性）。
`ts_delta(F,3)` 在季度数据上，只在财报发布后 3 天有非零值，其余时间恒为 0
⇒ 实际信号是「财报后 3 天的跳变」，一年只有 4 次有效信号，2023 年这 4 次全错就全废。

真正的「基本面改善」应该是**季度同比**：`ts_delta(F,66)`。

可被反驳的断言：若 `ts_delta(F,66)` 后 2023 年 2Y 仍 < 1.55，
则说明这批字段在 2023 年确实没有预测力，78YP86p1 方向彻底关闭。

## 3. 用例
| tag | 变化 | 逻辑 |
|---|---|---|
| s9_level | 去掉 ts_delta，直接 group_rank(winsorize(...),sector) | 测「质量水平」而非「质量改善」 |
| s10_qtr | ts_delta 3 -> 66 | 季度同比，匹配财报节奏 |

## 4. 判定
- 2Y >= 1.58 => 读 PC；PC <= 0.75 且 Sh >= 2.8 => 可交。
- 2Y 仍 < 1.55 => 78YP86p1 关闭，转结构复用。

## 5. 否定条件
1. 两条 2Y 都 < 1.55 => 关闭，不再调该字段族。
2. Sh 跌破 2.0 => 毁信号，关闭。"""

batch = {
    "tag": "us479_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s9_level", "expr": s9},
        {"tag": "s10_qtr", "expr": s10},
    ],
}
out = ROOT / "20_batches" / "us479_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  s9_level (no ts_delta) | s10_qtr (delta 66)")
print("s9 :", s9[:160])
print("s10:", s10[:160])
