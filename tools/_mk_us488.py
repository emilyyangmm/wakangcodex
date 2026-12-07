# -*- coding: utf-8 -*-
"""生成 us488_a：w0.5 的 2Y 补线（只差 0.06，换手 12.74%）。"""
import sys, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

c = BrainClient(); c.login()
d = c.get_alpha_details("d5aG7Ypj")   # w0.5：Sh2.69 Fit2.07 Tvr12.74% 2Y1.52 PC0.6933
base = d["regular"]["code"]
st = dict(d["settings"])
KEYS = ["instrumentType", "region", "universe", "delay", "decay", "neutralization",
        "truncation", "pasteurization", "unitHandling", "nanHandling", "maxTrade",
        "maxPosition", "language", "visualization", "startDate", "endDate", "simulationMode"]
settings = {k: st[k] for k in KEYS}
print("base:", settings["region"], settings["universe"], "decay", settings["decay"],
      "trunc", settings["truncation"])
assert settings["decay"] == 4

note = """【w0.5 的 2Y 补线：只差 0.06】

## 1. 权重曲线现状（快分量 = ts_delta(F,5)，decay 4，trunc 0.04）
| 权重 | alpha | Sh | Fit | Tvr | 2Y | PC | 可交 |
|---|---|---:|---:|---:|---:|---:|---|
| **0.3** | **E5QdaZEP** | **2.48** | **1.84** | **8.97%** | **PASS** | **0.6854** | **✓** |
| 0.5 | d5aG7Ypj | 2.69 | 2.07 | 12.74% | **1.52** | 0.6933 | ✗ 差0.06 |
| 0.7 | zqdVogZO | 2.60 | 1.98 | 11.07% | **1.55** | 0.6921 | ✗ 差0.03 |
| 1.0 | QP08jAzg | 2.84 | 2.22 | 13.17% | 1.56 | 0.7059 | ✗ |

w0.5 只差 2Y 0.06，换手 12.74% 已接近 15% 主题带。**这是最有希望跨过 15% 的点。**

## 2. 机制
已知 decay 提高能改善 2Y（0.3 权重下：decay 8→1.45 段已验证；decay 4 比 decay 2 的 2Y 高 0.05）。
w0.5 在 decay 4 下 2Y = 1.52，提高 decay 到 6/8 应能补上这 0.06，代价是换手小幅下降。

可被反驳的断言：若 decay 6 和 8 的 2Y 仍 < 1.58，
则 w0.5 这条线不存在可交版本，0.3（8.97%）就是全 PASS 上限，换手路线彻底关闭。

## 3. 用例
| tag | decay | 预期 |
|---|---|---|
| s27_w05_d6 | 6 | 2Y 升 0.03~0.05，换手 ~12% |
| s28_w05_d8 | 8 | 2Y 升 0.05~0.08，换手 ~11% |

## 4. 判定
- 2Y >= 1.58 且 sub/PC 全 PASS => **换手 11~12% 的最佳版本**，优先交。
- 仍 < 1.58 => 0.3 权重是最终版。

## 5. 否定条件
1. 两条 2Y 都 < 1.58 => 关闭，用 E5QdaZEP。
2. decay 只试 6/8 两档，不再扫。"""

batch = {
    "tag": "us488_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s27_w05_d6", "expr": base, "settings": {"decay": 6}},
        {"tag": "s28_w05_d8", "expr": base, "settings": {"decay": 8}},
    ],
}
out = ROOT / "20_batches" / "us488_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  w0.5 decay6 | w0.5 decay8")
