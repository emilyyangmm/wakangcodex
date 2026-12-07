# -*- coding: utf-8 -*-
"""生成 us481_a：gJa2K3G0 的 PC 余量加固（0.7000 太贴线）。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

c = BrainClient(); c.login()
d = c.get_alpha_details("gJa2K3G0")
base = d["regular"]["code"]
st = dict(d["settings"])
KEYS = ["instrumentType", "region", "universe", "delay", "decay", "neutralization",
        "truncation", "pasteurization", "unitHandling", "nanHandling", "maxTrade",
        "maxPosition", "language", "visualization", "startDate", "endDate", "simulationMode"]
settings = {k: st[k] for k in KEYS}
print("base:", settings["decay"], settings["truncation"], settings["neutralization"])

# s13: 第 4 腿 _4 -> _2（历史实测 PC 0.7559 -> 0.6000）
s13 = base.replace("operating_cashflow_stability_factor_4",
                   "operating_cashflow_stability_factor_2")
assert s13 != base

# s14: 加第 5 腿 cashflow_stability_score（分散，压 PC）
leg5 = "group_rank(winsorize(ts_backfill(cashflow_stability_score,120),std=4),sector)"
s14 = base + " + " + leg5
assert s14.count("group_rank(") == 5

note = """【gJa2K3G0 的 PC 余量加固：0.7000 太贴线】

## 1. 现状
`gJa2K3G0`（纯水平 4 腿 + trunc 0.04）：
Sh 2.20 / Fit 1.51 / Tvr 4.98% / Margin 23.67bp
sub-universe PASS / 2Y Sharpe PASS / **PC 0.7000 PASS**
CLUSTER 1.10 WARNING / MATCHES_THEMES WARNING（换手 4.98% 不在 15-30% 带）

全部硬指标 PASS，但 PC 0.7000 正好压线，读数稍有波动就会翻到 FAIL。

## 2. 机制
历史实测：同族零占用兄弟字段 `operating_cashflow_stability_factor_4 -> _2`
把 PC 从 0.7559 压到 0.6000，Sharpe 只从 4.22 掉到 3.83。
本 alpha 的第 4 腿正是 `_4`，换成 `_2` 应能把 PC 拉到 0.60~0.65，留出安全余量。

可被反驳的断言：若换 `_2` 后 PC 仍 > 0.69，
则这条 alpha 的 PC 不来自第 4 腿，而是 4 腿共同的基本面暴露，只能靠加腿分散。

## 3. 用例
| tag | 变化 | 目的 |
|---|---|---|
| s13_factor2 | 第 4 腿 `_4` -> `_2` | PC 0.7000 -> 0.60~0.65 |
| s14_add5 | 原 4 腿 + 第 5 腿 cashflow_stability_score | 分散压 PC，同时可能抬 sub |

## 4. 判定
- PC <= 0.68 且 Sh >= 1.9 且 sub/2Y 仍 PASS => 更稳的可交版本。
- PC 反而升 => 保留 gJa2K3G0 原版。

## 5. 否定条件
1. 两条 Sh 都跌破 1.58 => 关闭，直接用 gJa2K3G0。
2. 不再对同一字段换更多版本。"""

batch = {
    "tag": "us481_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s13_factor2", "expr": s13},
        {"tag": "s14_add5", "expr": s14},
    ],
}
out = ROOT / "20_batches" / "us481_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  s13 factor2 | s14 add5")
