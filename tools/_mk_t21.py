# -*- coding: utf-8 -*-
"""ra_tune_021：压缩旧腿腾出长度，加第 6 条（分析师预期变化）腿，并留一个压缩对照。"""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent


def Lfull(f, grp, vec=False, w=1.0):
    core = f"vec_avg({f})" if vec else f
    x = f"winsorize(ts_backfill({core},120),std=4)"
    body = f"group_rank({x},{grp}) + 0.3*group_rank(ts_delta({x},22),{grp})"
    return f"({body})" if w == 1.0 else f"{w}*({body})"


def Llean(f, grp, w=0.5):
    return f"{w}*group_rank(ts_backfill({f},120),{grp})"


GRP = "subindustry"
new_legs = Lfull("retained_earnings_3", GRP) + " + " + \
           Lfull("mean_estimate_fxadj_revenue_annual12_tribes", GRP, vec=True)
old_lean = " + ".join([Llean("analyst_coverage_depth", GRP),
                       Llean("cashflow_stability_score", GRP),
                       Llean("business_model_volatility_metric", GRP)])
sixth = Lfull("anl82_delta_salq_q3_predict", GRP)

a = new_legs + " + " + old_lean + " + " + sixth
b = new_legs + " + " + old_lean

NOTE = "\n".join([
    "【压缩旧腿腾长度，加第 6 条腿（分析师预期变化）】",
    "",
    "## 1. 已拿到三条全过硬门禁的候选",
    "| alpha | 分组 | Sh | Fit | tvr | margin | 子宇宙 | IS_LADDER | PC |",
    "|---|---|---:|---:|---|---:|---|---|---|",
    "| **LLKQdd82** | subindustry | **1.73** | **1.07** | 6.33% | 15.03bp | PASS 0.89/0.75 | PASS 2.14/2.02 | 计算中 |",
    "| akapEERx | industry | 1.61 | 1.02 | 6.51% | 15.32bp | PASS 0.79/0.70 | PASS 2.26/2.02 | 计算中 |",
    "| d5aG0JN2 | sector | 1.61 | 1.06 | 6.78% | 15.83bp | PASS 0.80/0.70 | PASS 2.28/2.02 | **0.7537 超线** |",
    "",
    "分组越细越好：sector 1.61 → industry 1.61 → subindustry **1.73**，子宇宙也从 0.80 抬到 0.89。",
    "加腿同时抬 Sharpe 又压 PC：4 腿 Sh1.45/PC0.7793 → 5 腿 Sh1.61/PC0.7537。",
    "",
    "## 2. 长度上限卡住了第 6 条腿",
    "实测：962 字符 OK，1012 字符 OK，**1338 字符 status=ERROR**（连 alpha 都建不出来）。上限约 1024。",
    "subindustry 五腿已 1012 字符，直接加腿必超。所以本批把三条旧腿**瘦身**：",
    "去掉 `winsorize` 与 `0.3*ts_delta(...,22)`，只留 `0.5*group_rank(ts_backfill(F,120),subindustry)`，",
    "每条从约 190 字符降到约 62 字符，腾出约 380 字符。",
    "",
    "## 3. 第 6 条腿选谁",
    "刷新 recency 扫描（已到 65 族）后新增的近期活字段里，`anl82_delta_salq_q3_predict`（analyst82，USA cov 1.0，users 仅 2）",
    "近两年 **1.26**（2021:1.14 2022:1.81 2023:0.71，连续三年正），全期 0.59。",
    "它是**分析师预期的变化量**，机制与「水平型价值」不同，理论上能压 PC。",
    "",
    "## 4. 用例（长度 __L6__ / __L5__ 字符）",
    "| tag | 结构 | 用途 |",
    "|---|---|---|",
    "| t21_6leg | 新2腿满权 + 旧3腿瘦身 + anl82 腿 | 主测 |",
    "| t21_ctrl5 | 新2腿满权 + 旧3腿瘦身（不加第6腿） | **压缩对照**，隔离「瘦身」本身的影响 |",
    "",
    "## 5. 判定",
    "- t21_6leg 的 Sh ≥1.58 且 PC <0.70 ⇒ 比 LLKQdd82 更稳的提交对象。",
    "- 若 t21_ctrl5 明显低于 1.73 ⇒ 瘦身丢了信号（winsorize 或趋势项有用），后续不再瘦身，改从别处省字符。",
    "- 若 t21_6leg 的 Sh 低于 LLKQdd82 但 PC 明显更低 ⇒ 说明新腿压 PC 有效，可只加它不瘦身（删掉一条旧腿换长度）。",
    "",
    "## 6. 否定条件",
    "1. 不用 `close` 做动量腿 —— USA users 69261 / alphas 742573，是全平台最拥挤字段，只会把 PC 推高。",
    "2. 不再加情绪类腿（margin 太薄，ra_tune_016 已证伪）。",
]).replace("__L6__", str(len(a))).replace("__L5__", str(len(b)))

spec = {
    "tag": "ra_tune_021",
    "note": NOTE,
    "settings": {
        "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
        "decay": 4, "neutralization": "STATISTICAL", "truncation": 0.04,
        "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
        "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR", "visualization": False,
        "startDate": "2014-01-01", "endDate": "2023-12-31", "simulationMode": "FULL",
    },
    "cases": [
        {"tag": "t21_6leg", "expr": a, "note": "6 腿，旧腿瘦身"},
        {"tag": "t21_ctrl5", "expr": b, "note": "5 腿压缩对照"},
    ],
}
dst = ROOT / "20_batches/ra_tune_021.json"
dst.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", dst, "len6", len(a), "len5", len(b))
