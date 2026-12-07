# -*- coding: utf-8 -*-
"""生成 ra_tune_015：时代平衡组合（新近有效腿 + 旧时代腿降权）。"""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def L(f, vec=False, w=1.0):
    core = f"vec_avg({f})" if vec else f
    x = f"winsorize(ts_backfill({core},120),std=4)"
    body = f"group_rank({x},sector) + 0.3*group_rank(ts_delta({x},22),sector)"
    return f"({body})" if w == 1.0 else f"{w}*({body})"

NEW1 = dict(f="retained_earnings_3", vec=False)                                  # fundamental23, 2Y 2.49
NEW2 = dict(f="mean_estimate_fxadj_revenue_annual12_tribes", vec=True)           # analyst_consensus, 2Y 2.12
OLD1 = dict(f="analyst_coverage_depth", vec=False)                               # ai_equity_alpha, 一阶 Sh1.59
OLD2 = dict(f="cashflow_stability_score", vec=False)                             # ai_equity_alpha

a = " + ".join([L(**NEW1), L(**NEW2), L(w=0.5, **OLD1)])
b = " + ".join([L(**NEW1), L(**NEW2), L(w=0.5, **OLD1), L(w=0.5, **OLD2)])

spec = {
 "tag": "ra_tune_015",
 "note": "【时代平衡：新近有效腿挑大梁，旧时代腿降权补全期 Sharpe】\n\n"
         "## 1. ra_tune_014 结果 —— 2Y 门被打穿了\n"
         "| alpha | 字段 | Sh | Fit | tvr | margin | 子宇宙 | **2Y** | 逐年 |\n"
         "|---|---|---:|---:|---|---:|---|---:|---|\n"
         "| leamVYvA | revenue_annual12_tribes | 1.04 | 0.56 | 7.1% | 10.04bp | PASS 0.70/0.45 | **PASS 2.12** | 2020:−1.81 2021:2.05 2022:2.42 2023:1.72 |\n"
         "| 6XMkwQjE | retained_earnings_3 | 0.85 | 0.41 | 6.9% | 8.41bp | PASS 0.61/0.37 | **PASS 2.49** | 2020:−1.79 2021:2.46 2022:2.72 2023:2.18 |\n\n"
         "对比 ra_tune_013 的 2Y −0.02 / −0.41：**2Y 不是调参问题，是选字段问题**。\n"
         "按「近两年 Sharpe」选种，2Y 从 FAIL 直接跳到 2.1~2.5。\n\n"
         "## 2. 但全期 Sharpe 又卡住了，而且原因相反\n"
         "拉全 10 年（`tools/_yr_all.py`）：\n"
         "```\n"
         "leamVYvA  2014:3.83 2015:1.77 2016:0.05 2017:0.06 2018:0.00 2019:0.46 2020:-1.81 2021:2.05 2022:2.42 2023:1.72\n"
         "6XMkwQjE  2014:2.07 2015:0.43 2016:-0.95 2017:0.51 2018:-0.28 2019:0.16 2020:-1.79 2021:2.46 2022:2.72 2023:2.18\n"
         "```\n"
         "两头强、中间（2016-2020）死。全期 1.04 = 这十年平均。\n"
         "**和 ai_equity_alpha 四腿正好互补**：那组 2014 有 4.69 但 2023 是 −1.01。\n\n"
         "## 3. 结论：单一字段的两种时代不可能同时满足两个门\n"
         "- 全期 Sharpe 1.58 要 2014-2018 出力 ⇒ 得用旧时代强的字段 ⇒ 2Y 崩。\n"
         "- 2Y 1.58 要 2022-2023 出力 ⇒ 得用新近强的字段 ⇒ 全期崩。\n"
         "⇒ **必须做时代平衡组合，且给旧时代腿降权**（旧腿只补全期，不能拖 2Y）。\n"
         "粗算：新腿 2.12/2.49 各权重 1，旧腿 2Y≈0 权重 0.5 ⇒ 2Y≈(2.12+2.49+0)/(2.5)≈1.84 > 1.58，仍有余量。\n\n"
         "## 4. 用例\n"
         "| tag | 结构 | 假设 |\n"
         "|---|---|---|\n"
         "| t15_bal3 | 新2腿(权重1) + analyst_coverage_depth(0.5) | 全期 Sharpe 抬升，2Y 仍过 |\n"
         "| t15_bal4 | 再加 cashflow_stability_score(0.5) | 旧时代贡献更多，看 2Y 还能剩多少余量 |\n\n"
         "每腿模板固定（ra_tune_012 验证过）：`group_rank(level,sector) + 0.3*group_rank(ts_delta(level,22),sector)`。\n"
         "⚠️ 3 个以上数据集混用 ⇒ **IS_LADDER 会重新生效**（单库免考）。本批同时把 IS_LADDER 读出来。\n\n"
         "## 5. 判定\n"
         "- Sh ≥1.58 且 Fit ≥1.0 且 2Y ≥1.58 且 子宇宙 ≥0.433×Sh 且 IS_LADDER ≥1.58 ⇒ 读 PC/SC 主推。\n"
         "- 若 bal4 的 2Y 掉到 1.58 以下 ⇒ 旧腿权重 0.5 太重，下批降到 0.25。\n"
         "- 若 IS_LADDER 不过 ⇒ 混库路线整体放弃，回到单库（fundamental23 内部找第二腿）。\n\n"
         "## 6. 否定条件\n"
         "1. 不因为 Fit 低就去抬换手——当前 7% 远低于 fitness 分母下限 0.125，抬换手只会更差。\n"
         "2. 不再回 ai_equity_alpha 单库四腿（2Y 已判死）。",
 "settings": {
  "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
  "decay": 4, "neutralization": "STATISTICAL", "truncation": 0.04,
  "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
  "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR", "visualization": False,
  "startDate": "2014-01-01", "endDate": "2023-12-31", "simulationMode": "FULL",
 },
 "cases": [
  {"tag": "t15_bal3", "expr": a, "note": "新2腿满权 + 旧1腿0.5"},
  {"tag": "t15_bal4", "expr": b, "note": "新2腿满权 + 旧2腿各0.5"},
 ],
}
dst = ROOT / "20_batches/ra_tune_015.json"
dst.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", dst)
print("bal3 len", len(a), "bal4 len", len(b))
