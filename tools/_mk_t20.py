# -*- coding: utf-8 -*-
"""ra_tune_020：d5aG0JN2 全门禁已过，只卡 PC 0.7537 —— 用更细分组打 PC。"""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent


def L(f, grp, vec=False, w=1.0):
    core = f"vec_avg({f})" if vec else f
    x = f"winsorize(ts_backfill({core},120),std=4)"
    body = f"group_rank({x},{grp}) + 0.3*group_rank(ts_delta({x},22),{grp})"
    return f"({body})" if w == 1.0 else f"{w}*({body})"


LEGS = [
    (dict(f="retained_earnings_3"), 1.0),
    (dict(f="mean_estimate_fxadj_revenue_annual12_tribes", vec=True), 1.0),
    (dict(f="analyst_coverage_depth"), 0.5),
    (dict(f="cashflow_stability_score"), 0.5),
    (dict(f="business_model_volatility_metric"), 0.5),
]


def build(grp):
    return " + ".join(L(grp=grp, w=w, **kw) for kw, w in LEGS)


a, b = build("industry"), build("subindustry")

NOTE = "\n".join([
    "【全门禁已过，只卡 PC 0.7537 —— 用更细分组打 PC】",
    "",
    "## 1. d5aG0JN2 是今天第一条全过的候选",
    "`retained_earnings_3` + `revenue_annual12_tribes`（满权）+ `analyst_coverage_depth` / `cashflow_stability_score` /",
    "`business_model_volatility_metric`（各 0.5），模板 `group_rank(level,sector)+0.3*group_rank(ts_delta(level,22),sector)`，",
    "STATISTICAL / d4 / trunc0.04 / FULL / TOP3000。",
    "",
    "| 项 | 值 |",
    "|---|---|",
    "| Sharpe | **1.61** PASS（线 1.58） |",
    "| Fitness | **1.06** PASS（线 1.0） |",
    "| 换手 | 6.78% PASS |",
    "| margin | **15.83bp** |",
    "| 子宇宙 | 0.80 PASS（线 0.70） |",
    "| IS_LADDER | 2.28 PASS（线 2.02） |",
    "| 集中度 / 换手 / 金字塔 | 全 PASS |",
    "| **PROD_CORRELATION** | **0.7537 → 超 0.70** |",
    "| SELF_CORRELATION | 0.5794 PASS |",
    "",
    "逐年：2014:4.45 2015:2.67 2016:0.98 2017:1.01 2018:1.05 2019:1.21 2020:-1.23 2021:2.83 2022:2.62 2023:1.17",
    "**十年里九年为正**，只有 2020 负 —— 时代平衡结构按设计生效了。",
    "",
    "## 2. 加腿确实在压 PC（实测）",
    "| alpha | 腿数 | Sh | PC |",
    "|---|---:|---:|---:|",
    "| npaE2Vll | 4 | 1.45 | 0.7793 |",
    "| d5aG0JN2 | 5 | **1.61** | **0.7537** |",
    "多一条腿同时抬 Sharpe 又降 PC，方向正确。但 0.7537 仍高于 0.70。",
    "",
    "## 3. 本批：只动分组粒度这一个参数",
    "生产池里的高相关对象大概率是「行业中性价值」类 alpha。把分组从 `sector` 换成更细的",
    "`industry` / `subindustry`，残差结构会变，与生产池的重叠应下降，Sharpe 可能小幅波动。",
    "",
    "| tag | 分组 | 假设 |",
    "|---|---|---|",
    "| t20_ind | industry | PC 下降，Sharpe 大致持平 |",
    "| t20_subind | subindustry | PC 降更多，Sharpe 可能掉（组内样本少、噪声大） |",
    "",
    "## 4. 判定",
    "- 任一例 Sh ≥1.58 且 Fit ≥1.0 且 子宇宙 ≥0.433×Sh 且 IS_LADDER ≥2.02 且 **PC <0.70** ⇒ 直接可提交。",
    "- 若 PC 仍在 0.70~0.76 但 Sh ≥1.61 ⇒ 可走「Sharpe 高出对照 10%」豁免，需你在提交页确认对照 alpha。",
    "- 若 PC 不降反升 ⇒ 分组不是 PC 来源，改打权重（降 retained_earnings 权重）。",
    "",
    "## 5. 关于 017/018 的 ERROR（已定位）",
    "bal7 表达式 **1338 字符** 导致整批 status=ERROR、子 alpha 404；bal5 **962 字符** 正常跑完。",
    "⇒ 长度上限在 962~1338 之间。以后多腿必须压缩：旧腿去掉 `winsorize` 与 `0.3*ts_delta` 项可省一半字符。",
    "本批两个表达式都是 962 字符量级，安全。",
])

spec = {
    "tag": "ra_tune_020",
    "note": NOTE,
    "settings": {
        "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
        "decay": 4, "neutralization": "STATISTICAL", "truncation": 0.04,
        "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
        "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR", "visualization": False,
        "startDate": "2014-01-01", "endDate": "2023-12-31", "simulationMode": "FULL",
    },
    "cases": [
        {"tag": "t20_ind", "expr": a, "note": "industry 分组"},
        {"tag": "t20_subind", "expr": b, "note": "subindustry 分组"},
    ],
}
dst = ROOT / "20_batches/ra_tune_020.json"
dst.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", dst, "len", len(a), len(b))
