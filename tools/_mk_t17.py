# -*- coding: utf-8 -*-
"""生成 ra_tune_018：继续加旧时代腿（单调抬全期 Sharpe 的唯一已验证杠杆）。"""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def L(f, vec=False, w=1.0):
    core = f"vec_avg({f})" if vec else f
    x = f"winsorize(ts_backfill({core},120),std=4)"
    body = f"group_rank({x},sector) + 0.3*group_rank(ts_delta({x},22),sector)"
    return f"({body})" if w == 1.0 else f"{w}*({body})"

RE  = dict(f="retained_earnings_3", vec=False)
REV = dict(f="mean_estimate_fxadj_revenue_annual12_tribes", vec=True)
ACD = dict(f="analyst_coverage_depth", vec=False)
CFS = dict(f="cashflow_stability_score", vec=False)
BMV = dict(f="business_model_volatility_metric", vec=False)   # 一阶 Sh1.57 / margin 9.42bp
AU2 = dict(f="asset_utilization_score_2", vec=False)          # 一阶 Sh1.15 / margin 6.45bp
DCR = dict(f="debt_coverage_ratio_metric_6", vec=False)         # 一阶 Sh1.03 / margin 6.31bp

base = " + ".join([L(**RE), L(**REV), L(w=0.5, **ACD), L(w=0.5, **CFS)])
a = base + " + " + L(w=0.5, **BMV)
b = base + " + " + L(w=0.5, **BMV) + " + " + L(w=0.5, **AU2) + " + " + L(w=0.5, **DCR)

spec = {
 "tag": "ra_tune_018",
 "note": "【继续加旧时代腿（017 因字段名错整批 ERROR，本批修正）：唯一被验证能单调抬全期 Sharpe 的杠杆】\n\n"
         "## 1. ra_tune_016 是负结果 —— 新闻腿不加分\n"
         "| alpha | 结构 | Sh | Fit | tvr | margin | 子宇宙 | IS_LADDER |\n"
         "|---|---|---:|---:|---|---:|---|---|\n"
         "| N1PZrgLg | bal4 + 新闻腿 1.0 | 1.40 | 0.84 | **13.8%** | **7.12bp** | PASS 0.86/0.61 | PASS 2.19/2.02 |\n"
         "| blawqoJR | bal4 + 新闻腿 0.5 | 1.44 | 0.92 | 10.2% | 9.90bp | PASS 0.84/0.62 | PASS 2.28/2.02 |\n"
         "| （对照）npaE2Vll | bal4 | **1.45** | **0.92** | 7.0% | **14.24bp** | PASS 0.80/0.63 | PASS 2.28/2.02 |\n\n"
         "权重 1.0 明显更差（1.40 < 1.45），0.5 与不加持平。换手从 7.0% 抬到 13.8%、margin 从 14.24 掉到 7.12。\n"
         "**教训：近两年 Sharpe 高 ≠ 有增量。`sentiment1_aggregate_total` 一阶 margin 只有 6.21bp、换手 17.7%，\n"
         "每笔利润太薄，加进来只稀释不增益。以后选腿必须同时看 margin 与换手，不能只看近两年 Sharpe。**\n\n"
         "## 2. 回到唯一验证过的杠杆：加旧时代腿\n"
         "已实测单调：无旧腿 1.04 → 1 条旧腿 1.29 → 2 条旧腿 1.45。\n"
         "本批从 ai_equity_alpha 的 8 条实测里挑 margin 最好的三条（一阶 margin 9.42 / 6.45 / 6.31bp）：\n"
         "`business_model_volatility_metric`(Sh1.57)、`asset_utilization_score_2`(1.15)、`debt_coverage_ratio_metric`(1.03)。\n\n"
         "## 3. 用例\n"
         "| tag | 结构 | 预期 |\n"
         "|---|---|---|\n"
         "| t17_bal5 | bal4 + BMV 0.5（5 腿） | Sh ~1.52 |\n"
         "| t17_bal7 | bal4 + BMV/AU2/DCR 各 0.5（7 腿） | Sh ~1.55~1.60，看能否越过 1.58 |\n\n"
         "## 4. 判定\n"
         "- 越过 1.58 且 Fit ≥1.0 且 IS_LADDER ≥2.02 ⇒ 读 PC/SC，报你决定提交。\n"
         "- 若 7 腿仍 <1.58 ⇒ 旧腿加法的边际收益见顶（1.29→1.45→?），说明瓶颈在两条新腿本身太弱（0.85/1.04），\n"
         "  下一步必须换更强的近两年腿，而不是继续堆旧腿。\n"
         "- 若 IS_LADDER 掉到 2.02 以下 ⇒ 旧腿权重已到上限，后续只能换腿不能加权。\n\n"
         "## 5. 上一批 017 的失败（已修）
`debt_coverage_ratio_metric` 在 USA **不存在**（`tools/query.py field` 只给出 `_metric2` VECTOR 与 `_metric_6` MATRIX），
整批 multi-sim 直接 status=ERROR、两个子 alpha 全无 `is` 数据。已改用 `debt_coverage_ratio_metric_6`（MATRIX cov 0.911）。
**教训：字段名必须逐个过 `query.py field` 确认所在 region 的 type，不能照抄旧记录。**

## 6. 否定条件\n"
         "1. 不再加 news / 情绪类腿（margin 太薄，已证伪）。\n"
         "2. 不动 decay/truncation（0.08/0.04/0.02 结果字节级一致）。",
 "settings": {
  "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
  "decay": 4, "neutralization": "STATISTICAL", "truncation": 0.04,
  "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
  "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR", "visualization": False,
  "startDate": "2014-01-01", "endDate": "2023-12-31", "simulationMode": "FULL",
 },
 "cases": [
  {"tag": "t17_bal5", "expr": a, "note": "bal4 + BMV 0.5"},
  {"tag": "t17_bal7", "expr": b, "note": "bal4 + BMV/AU2/DCR 各 0.5"},
 ],
}
dst = ROOT / "20_batches/ra_tune_018.json"
dst.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", dst, "len", len(a), len(b))
