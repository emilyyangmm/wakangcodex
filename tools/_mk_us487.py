# -*- coding: utf-8 -*-
"""生成 us487_a：快分量权重 0.5 / 0.7（换手与 2Y 的中间点）。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

c = BrainClient(); c.login()
d = c.get_alpha_details("E5QdaZEP")
base = d["regular"]["code"]
st = dict(d["settings"])
KEYS = ["instrumentType", "region", "universe", "delay", "decay", "neutralization",
        "truncation", "pasteurization", "unitHandling", "nanHandling", "maxTrade",
        "maxPosition", "language", "visualization", "startDate", "endDate", "simulationMode"]
settings = {k: st[k] for k in KEYS}
print("base:", settings["region"], settings["universe"], settings["decay"], settings["truncation"])
print("fast weight count:", base.count("0.3*group_rank("))
assert base.count("0.3*group_rank(") == 4

s25 = base.replace("0.3*group_rank(", "0.5*group_rank(")
s26 = base.replace("0.3*group_rank(", "0.7*group_rank(")
for n, e in (("s25", s25), ("s26", s26)):
    assert e.count("(") == e.count(")"), n

note = """【快分量权重 0.5 / 0.7：换手与 2Y 的中间点】

## 1. 已有权重曲线（快分量 = ts_delta(F,5)）
| 权重 | alpha | Sh | Fit | Tvr | sub | 2Y | PC |
|---|---|---:|---:|---:|---|---:|---:|
| 0 | gJa2K3G0 | 2.20 | 1.51 | 4.98% | PASS | PASS | 0.7000 |
| **0.3** | **E5QdaZEP** | **2.48** | **1.84** | **8.97%** | **PASS** | **PASS** | **0.6854** |
| 1.0 | QP08jAzg | 2.84 | 2.22 | 13.17% | 1.20 FAIL | 1.56 FAIL | 0.7059 |
| 1.5 | RRegYoze | 2.76 | 2.19 | 11.57% | 1.18 FAIL | PASS | 0.7020 |

0.3 全 PASS，1.0 三项 FAIL。中间点 0.5 / 0.7 没试过。

## 2. 机制
权重越大，快分量（5 天差分）占比越高 ⇒ 换手越高、Sharpe 越高，
但 2Y 和 sub 越差、PC 越高。0.3 是已验证的甜点，0.5 可能是「换手更高且仍全 PASS」的边界。

可被反驳的断言：若 0.5 的 2Y 已 < 1.58，
则 8.97% 就是全 PASS 的换手上限，中间点不存在，提换手这条路彻底关闭。

## 3. 用例
| tag | 权重 | 预期换手 |
|---|---|---|
| s25_w05 | 0.5 | ~10% |
| s26_w07 | 0.7 | ~11.5% |

## 4. 判定
- 换手 10~14% 且 sub/2Y/PC 全 PASS => 比 E5QdaZEP 更好的版本，优先交。
- 2Y 或 PC 破 => 0.3 是上限，交 E5QdaZEP。

## 5. 否定条件
1. 两条都有 FAIL => 关闭权重路线，0.3 为最终版。
2. 权重只试到 0.7，不再细分。"""

batch = {
    "tag": "us487_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s25_w05", "expr": s25},
        {"tag": "s26_w07", "expr": s26},
    ],
}
out = ROOT / "20_batches" / "us487_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  s25 w0.5 | s26 w0.7")
