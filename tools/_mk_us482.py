# -*- coding: utf-8 -*-
"""生成 us482_a：把换手从 4.98% 拉向 15% 主题带（混合快慢信号）。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

c = BrainClient(); c.login()
d = c.get_alpha_details("gJa2K3G0")   # 全 PASS 版本：纯水平 4 腿 + decay8 + trunc0.04
base = d["regular"]["code"]
st = dict(d["settings"])
KEYS = ["instrumentType", "region", "universe", "delay", "decay", "neutralization",
        "truncation", "pasteurization", "unitHandling", "nanHandling", "maxTrade",
        "maxPosition", "language", "visualization", "startDate", "endDate", "simulationMode"]
settings = {k: st[k] for k in KEYS}
print("base:", settings["decay"], settings["truncation"])

legs = [x.strip() for x in base.split(" + ")]
assert len(legs) == 4, len(legs)
inners = []
for leg in legs:
    assert leg.startswith("group_rank(") and leg.endswith(",sector)"), leg
    inners.append(leg[len("group_rank("):-len(",sector)")])
print("inner[0]:", inners[0])


def mix(extra_tpl):
    """每腿 = 纯水平 + w * 快分量。extra_tpl 里 {inner} 占位。"""
    out = []
    for leg, inner in zip(legs, inners):
        out.append(leg + " + " + extra_tpl.format(inner=inner))
    return " + ".join(out)


# s15: 加 0.3 * ts_zscore(inner,22)  —— 22 天 z 分数，变化快
s15 = mix("0.3*group_rank(ts_zscore({inner},22),sector)")
# s16: 加 0.3 * ts_delta(inner,5)    —— 5 天差分
s16 = mix("0.3*group_rank(ts_delta({inner},5),sector)")

for name, e in (("s15", s15), ("s16", s16)):
    assert e.count("(") == e.count(")"), name
    print(name, "bal ok, group_rank x", e.count("group_rank("))

note = """【把换手从 4.98% 拉进 15% 主题带：混合快慢信号】

## 1. 问题
`gJa2K3G0` 全部硬指标 PASS（Sh 2.20 / Fit 1.51 / sub PASS / 2Y PASS / PC 0.7000），
但换手只有 4.98%，不在 USA/D1 turnover 15~30% 主题带，MATCHES_THEMES 是 WARNING，拿不到主题乘数。

## 2. 为什么换手低
纯水平基本面信号（流动比率、信用风险、分析师情绪、现金流稳定性）季度更新，
一年只有 4 次变化，天然低换手。

## 3. 已知矛盾
| 信号形态 | 换手 | 2Y |
|---|---:|---:|
| ts_delta(3) 事件型 | 19.8% | 1.28 FAIL（2023 崩） |
| 纯水平 | 5.0% | PASS |
| ts_zscore(66) | 7.5% | 1.17 FAIL |

快信号换手够但 2023 崩；慢信号 2Y 过但换手不够。**中间态只能靠权重混合。**

## 4. 用例（每腿 = 纯水平 + 0.3 × 快分量）
| tag | 快分量 | 预期换手 |
|---|---|---|
| s15_z22 | `ts_zscore(inner,22)` | ~10% |
| s16_d5 | `ts_delta(inner,5)` | ~12% |

## 5. 判定
- 换手 >= 15% 且 sub/2Y 仍 PASS 且 PC <= 0.70 => 直接可交且有主题乘数。
- 换手 10~14% 且 2Y 过 => 可以加大权重到 0.5 再试一轮。
- 2Y 跌破 1.58 => 混合毁掉 2023，此路关闭，用 gJa2K3G0 低换手版提交。

## 6. 否定条件
1. 两条 2Y 都 < 1.58 => 换手与 2Y 不可兼得，关闭。
2. 权重只试 0.3 / 0.5 两档，不再细分扫参。"""

batch = {
    "tag": "us482_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s15_z22", "expr": s15},
        {"tag": "s16_d5", "expr": s16},
    ],
}
out = ROOT / "20_batches" / "us482_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  s15_z22 | s16_d5")
print("s15 leg0:", s15.split(" + ")[0][:200])
