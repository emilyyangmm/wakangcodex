# -*- coding: utf-8 -*-
"""生成 us483_a：加大快分量权重，把换手推过 15% 主题带。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

c = BrainClient(); c.login()
d = c.get_alpha_details("qM7RdYrO")   # 0.3 权重版：Sh2.48 Fit1.83 Tvr7.3% PC0.6868 全PASS
st = dict(d["settings"])
KEYS = ["instrumentType", "region", "universe", "delay", "decay", "neutralization",
        "truncation", "pasteurization", "unitHandling", "nanHandling", "maxTrade",
        "maxPosition", "language", "visualization", "startDate", "endDate", "simulationMode"]
settings = {k: st[k] for k in KEYS}
print("base:", settings["decay"], settings["truncation"], settings["neutralization"])

# qM7RdYrO 每条腿形如：
#   group_rank(winsorize(...),sector) + 0.3*group_rank(ts_zscore(winsorize(...),22),sector)
# 把 0.3* 换成新权重即可
base = d["regular"]["code"]
assert base.count("0.3*group_rank(") == 4, base.count("0.3*group_rank(")

s17 = base.replace("0.3*group_rank(", "1.0*group_rank(")
s18 = base.replace("0.3*group_rank(", "1.5*group_rank(")
for n, e in (("s17", s17), ("s18", s18)):
    assert e.count("(") == e.count(")"), n
    print(n, "bal ok, group_rank x", e.count("group_rank("))

note = """【换手冲 15% 主题带：加大快分量权重】

## 1. 0.3 权重版的实测（us482_a）
| tag | 快分量 | Sh | Fit | Tvr | sub | 2Y | PC |
|---|---|---:|---:|---:|---|---:|---:|
| gJa2K3G0 | 无（纯水平） | 2.20 | 1.51 | 4.98% | PASS | PASS | 0.7000 |
| **qM7RdYrO** | 0.3 x ts_zscore22 | **2.48** | **1.83** | 7.30% | PASS | PASS | **0.6868** |
| blawMrZ6 | 0.3 x ts_delta5 | 2.45 | 1.80 | 6.67% | PASS | PASS | 0.6924 |

**关键发现**：混入快分量不只提换手，还同时抬 Sharpe（2.20→2.48）、抬 Fit（1.51→1.83）、
降 PC（0.7000→0.6868）。慢信号的 2023 问题没被破坏，快分量补了收益。

## 2. 换手外推
权重 0 → 4.98%，权重 0.3 → 7.30%，每 0.1 权重约 +0.77 个百分点。
要到 15% 需要权重 1.3 左右。

## 3. 用例
| tag | 权重 | 预期换手 |
|---|---|---|
| s17_w10 | 1.0 | ~12.7% |
| s18_w15 | 1.5 | ~16.5% |

## 4. 判定
- 换手 15~30% 且 sub/2Y 仍 PASS 且 PC <= 0.70 => **完美版本**（进主题带 + 全 PASS + 有乘数）。
- 换手 12~14% 且其余仍 PASS => 权重 1.2~1.3 再补一档。
- 2Y 跌破 1.58 或 sub 跌破 => 快分量过重，回退到 qM7RdYrO。

## 5. 否定条件
1. 两条 2Y 都 < 1.58 => 换手 15% 与 2Y 不可兼得，用 qM7RdYrO（7.3%）提交。
2. 权重只试 1.0 / 1.5 两档，不再细分。"""

batch = {
    "tag": "us483_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s17_w10", "expr": s17},
        {"tag": "s18_w15", "expr": s18},
    ],
}
out = ROOT / "20_batches" / "us483_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  s17 w1.0 | s18 w1.5")
