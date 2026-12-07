# -*- coding: utf-8 -*-
"""生成 us486_a：单腿 ARC（唯一能凑够 2 个 child 的字段）。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

c = BrainClient(); c.login()
d = c.get_alpha_details("E5QdaZEP")
base = d["regular"]["code"]

legs = [x.strip() for x in base.split(" + ")]
print("segments:", len(legs))
for i, s in enumerate(legs):
    tag = ""
    for f in ("current_ratio", "credit_risk", "analyst_sentiment", "operating_cashflow"):
        if f in s:
            tag = f
    print(f"  [{i}] {tag:20s} {'FAST' if s.startswith('0.3*') else 'LEVEL'}")

# operating_cashflow 的两段
idx = [i for i, s in enumerate(legs) if "operating_cashflow_stability_factor_4" in s]
assert len(idx) == 2, idx
lvl, fast = legs[idx[0]], legs[idx[1]]
assert not lvl.startswith("0.3*") and fast.startswith("0.3*"), (lvl[:40], fast[:40])

single_mix = lvl + " + " + fast
print("\nsingle (mix):", single_mix[:220])

note = """【单腿 ARC：唯一能凑够 2 个 child 的字段】

## 1. ARC 的硬结构（tools/ra_run.py 反查确认）
- type = REGION_AGNOSTIC，region=ALL，universe=LARGE
- 平台按字段覆盖自动生成 child，**上限 4：USA / EUR / ASI / GLB**
- 闸门 **MIN_SUBMITTABLE_CHILDREN = 2**
- 必须逐条 POST，用数组会整批 CANCELLED

## 2. 4 腿为什么做不成 ARC
| 字段 | USA | GLB | EUR | ASI |
|---|---|---|---|---|
| current_ratio_score | .91 | 缺 | 缺 | 缺 |
| credit_risk_trend | .91 | 缺 | 缺 | 缺 |
| analyst_sentiment_trend | .91 | 缺 | 缺 | 缺 |
| operating_cashflow_stability_factor_4 | .90 | **缺** | .86 | 1.0 |

4 腿只有 **USA 一个 child** < 2 ⇒ **连提交资格都没有**。
（AMR 也不是 child，us485_a 跑 AMR 只是额外探路，结果 Sh 0.69 崩。）

## 3. 唯一可行：单腿 operating_cashflow_stability_factor_4
它有 USA / EUR / ASI 三个 child，满足 >= 2。

历史实测（ra19_a，ts_delta 形态）：EUR 0.24 / USA 3.91 / ASI 0.55 —— 跨区崩。
但那是 ts_delta 事件形态；本次是纯水平 + 0.3×z22 混合形态。

可被反驳的断言：若单腿 ARC 的父节点 Sharpe < 1.58，
则这批基本面字段只有美股有效，ARC 方向彻底关闭。

## 4. 用例（decay 4 / trunc 0.04 / STATISTICAL）
| tag | 结构 |
|---|---|
| s23_single_mix | 水平 + 0.3×ts_zscore(22) |
| s24_single_lvl | 纯水平（无快分量） |

## 5. 判定
- 父节点 Sh >= 1.58 且 Fit >= 1.0 => 读 PC；EUR/ASI 侧无人挖，PC 可能极低。
- Sh < 1.58 => ARC 关闭，用 USA 版 E5QdaZEP 提交。

## 6. 否定条件
1. 父节点 Sh < 1.58 => 关闭 ARC，不再试其他区。
2. child 数 < 2 => 平台拒，记录后关闭。
3. 不在 ARC 上连续换 universe 超过 2 档。"""

settings = {
    "instrumentType": "EQUITY", "region": "ALL", "universe": "LARGE", "delay": 1,
    "decay": 4, "neutralization": "STATISTICAL", "truncation": 0.04,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}
batch = {
    "tag": "us486_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s23_single_mix", "expr": single_mix},
        {"tag": "s24_single_lvl", "expr": lvl},
    ],
}
out = ROOT / "20_batches" / "us486_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  s23 single_mix | s24 single_lvl")
