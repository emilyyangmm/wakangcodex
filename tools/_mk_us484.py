# -*- coding: utf-8 -*-
"""生成 us484_a：降 decay 提换手（不改信号形态，对 PC 影响最小）。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

c = BrainClient(); c.login()
d = c.get_alpha_details("qM7RdYrO")   # 全 PASS 最优版：Sh2.48 Fit1.83 Tvr7.3% PC0.6868
st = dict(d["settings"])
KEYS = ["instrumentType", "region", "universe", "delay", "decay", "neutralization",
        "truncation", "pasteurization", "unitHandling", "nanHandling", "maxTrade",
        "maxPosition", "language", "visualization", "startDate", "endDate", "simulationMode"]
settings = {k: st[k] for k in KEYS}
print("base decay:", settings["decay"], "trunc:", settings["truncation"])

base = d["regular"]["code"]
note = """【降 decay 提换手：不改信号形态，对 PC 影响最小】

## 1. 权重路线已走到头
| 快分量权重 | alpha | Sh | Fit | Tvr | sub | 2Y | PC |
|---|---|---:|---:|---:|---|---:|---:|
| 0（纯水平） | gJa2K3G0 | 2.20 | 1.51 | 4.98% | PASS | PASS | 0.7000 |
| **0.3** | **qM7RdYrO** | **2.48** | **1.83** | **7.30%** | **PASS** | **PASS** | **0.6868** |
| 1.0 | QP08jAzg | 2.84 | 2.22 | 13.17% | 1.20 FAIL | 1.56 FAIL | 0.7059 FAIL |
| 1.5 | RRegYoze | 2.76 | 2.19 | 11.57% | 1.18 FAIL | PASS | 0.7020 FAIL |

权重 1.0 把换手推到 13.17%，但 sub / 2Y / PC 三项同时贴线失败。
**换手与可交性在这条线上是对立的。**

## 2. 最后一个不改信号形态的杠杆：decay
decay 是持仓平滑，只影响换手，不改变信号方向。当前 decay 8、换手 7.30%。
降到 2 / 4 应能把换手抬到 9~11%，而 PC 变化通常很小（历史实测 decay 8/10/12 对 PC 只差 0.009）。

可被反驳的断言：若 decay 降到 2 后换手仍 < 11%，
则这条 alpha 的换手由信号本身决定，decay 不是瓶颈，7.30% 就是上限。

## 3. 用例
| tag | decay | 预期换手 |
|---|---|---|
| s19_d2 | 2 | ~9-10% |
| s20_d4 | 4 | ~8-9% |

## 4. 判定
- 换手 >= 15% 且全 PASS => 完美版本。
- 换手 10~14% 且全 PASS => 比 qM7RdYrO 好，优先交这个。
- 全 PASS 但换手仍 < 10% => 7.30% 是上限，交 qM7RdYrO。

## 5. 否定条件
1. decay 已试 8/4/2 三档，不再往下扫（decay 1 会过度拟合当日噪声）。
2. 任一条 2Y 或 sub 跌破 => 回退 qM7RdYrO。"""

batch = {
    "tag": "us484_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s19_d2", "expr": base, "settings": {"decay": 2}},
        {"tag": "s20_d4", "expr": base, "settings": {"decay": 4}},
    ],
}
out = ROOT / "20_batches" / "us484_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  s19 decay2 | s20 decay4")
