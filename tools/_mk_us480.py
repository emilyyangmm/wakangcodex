# -*- coding: utf-8 -*-
"""生成 us480_a：rK7xLLp1 的 sub-universe 攻坚（只差 0.01）。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

c = BrainClient(); c.login()

# 直接用 rK7xLLp1 的表达式（纯水平，已验证 PC 0.6982 PASS / 2Y 过线 / 只差 sub 0.01）
d = c.get_alpha_details("rK7xLLp1")
base = d["regular"]["code"]
st = dict(d["settings"])
KEYS = ["instrumentType", "region", "universe", "delay", "decay", "neutralization",
        "truncation", "pasteurization", "unitHandling", "nanHandling", "maxTrade",
        "maxPosition", "language", "visualization", "startDate", "endDate", "simulationMode"]
settings = {k: st[k] for k in KEYS}
print("base settings:", settings["decay"], settings["truncation"], settings["neutralization"])
print("base code:", base[:180])

note = """【rK7xLLp1 的 sub-universe 攻坚：只差 0.01】

## 1. 现状（第五轮意外收获）
`rK7xLLp1` = 去掉 ts_delta 的纯水平信号：
```
group_rank(winsorize(ts_backfill(F,120),std=4),sector) × 4 相加
```
USA / TOP3000 / D1 / decay 14 / STATISTICAL / trunc 0.08 / FULL

| 项 | 值 | 判定 |
|---|---:|---|
| Sharpe | 2.16 | PASS |
| Fitness | 1.46 | PASS |
| 换手 | 4.66% | PASS |
| Margin | 24.69bp | 很好 |
| **2Y Sharpe** | **过线** | **PASS** |
| **PROD_CORRELATION** | **0.6982** | **PASS** |
| **LOW_SUB_UNIVERSE_SHARPE** | **0.93（限 0.94）** | **FAIL，差 0.01** |
| CLUSTER_TEST | 1.08 | WARNING |

**只差 sub-universe 0.01。** 这是今天最接近可交的一条。

## 2. 机制
sub-universe 门槛是主 Sharpe 的 0.433 倍（0.94 / 2.16 = 0.435）。
sub 衡量的是小市值子集的 Sharpe，反映持仓是否过度集中在大盘股。

truncation 0.08 允许单股权重到 8%，小盘股容易被截断到 0。
降低 trunc 让持仓更分散，小盘股权重上升，sub 应能抬升。

可被反驳的断言：若 trunc 降到 0.04 后 sub 仍 < 0.94，
则 sub 低不是持仓集中问题，而是信号在小盘股本身失效，此路关闭。

## 3. 用例
| tag | 变化 | 目的 |
|---|---|---|
| s11_trunc04 | trunc 0.08 -> 0.04 | 分散持仓，抬 sub |
| s12_trunc04_d8 | trunc 0.04 + decay 8 | 同时提高换手（4.66% 太低，想靠向 15% 主题带） |

## 4. 判定
- sub >= 0.94 且 2Y 仍过线 => 读 PC；PC <= 0.72 且 Sh >= 2.0 => 可交。
- PC 涨到 > 0.72 => 回退到 rK7xLLp1。

## 5. 否定条件
1. 两条 sub 都 < 0.94 => 关闭，改从 6XMk11mO（季度差分，无 FAIL，PC 0.7204）走 10% 豁免。
2. Sh 跌破 1.58 => 关闭。
3. trunc 只试 2 档，不再扫。"""

batch = {
    "tag": "us480_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s11_trunc04", "expr": base, "settings": {"truncation": 0.04}},
        {"tag": "s12_trunc04_d8", "expr": base, "settings": {"truncation": 0.04, "decay": 8}},
    ],
}
out = ROOT / "20_batches" / "us480_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  s11 trunc0.04 | s12 trunc0.04+decay8")
