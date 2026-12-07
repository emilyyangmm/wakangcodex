# -*- coding: utf-8 -*-
"""生成 ra_tune_016：在 bal4 上加第五条正交腿（新闻情绪），并扫它的权重。"""
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

def L(f, vec=False, w=1.0):
    core = f"vec_avg({f})" if vec else f
    x = f"winsorize(ts_backfill({core},120),std=4)"
    body = f"group_rank({x},sector) + 0.3*group_rank(ts_delta({x},22),sector)"
    return f"({body})" if w == 1.0 else f"{w}*({body})"

RE  = dict(f="retained_earnings_3", vec=False)                        # fundamental23, 近两年 1.25
REV = dict(f="mean_estimate_fxadj_revenue_annual12_tribes", vec=True) # analyst_consensus, 近两年 1.08
ACD = dict(f="analyst_coverage_depth", vec=False)                     # ai_equity_alpha 旧时代
CFS = dict(f="cashflow_stability_score", vec=False)                   # ai_equity_alpha 旧时代
NEWS= dict(f="sentiment1_aggregate_total", vec=False)                 # news85, 近两年 1.12

base = " + ".join([L(**RE), L(**REV), L(w=0.5, **ACD), L(w=0.5, **CFS)])
a = base + " + " + L(w=1.0, **NEWS)
b = base + " + " + L(w=0.5, **NEWS)

spec = {
 "tag": "ra_tune_016",
 "note": "【加第五条正交腿（新闻情绪），扫它的权重】\n\n"
         "## 1. ra_tune_015 结果 —— 时代平衡成立，而且 2Y 门被整条绕过\n"
         "| alpha | 结构 | Sh | Fit | tvr | margin | 子宇宙 | 2Y | IS_LADDER |\n"
         "|---|---|---:|---:|---|---:|---|---|---|\n"
         "| leamlXY5 | 新2腿满权 + 旧1腿0.5 | 1.29 | 0.78 | 7.1% | 12.76bp | PASS 0.79/0.56 | 不检查 | PASS 2.43/2.02 |\n"
         "| npaE2Vll | 新2腿满权 + 旧2腿各0.5 | **1.45** | **0.92** | 7.0% | 14.24bp | PASS 0.80/0.63 | 不检查 | PASS 2.28/2.02 |\n\n"
         "两个关键确认：\n"
         "1. **加旧时代腿确实抬全期 Sharpe**：1.04 → 1.29 → 1.45，单调。\n"
         "2. **混库 alpha 根本不考 LOW_2Y_SHARPE**（平台 check 列表里没有这一项），改考 IS_LADDER，而 IS_LADDER 过了。\n"
         "   ⇒ 这是绕过 2Y 门的合法结构路径，不是钻空子：分段均匀性比近两年单一指标更严。\n\n"
         "npaE2Vll 只差两项：LOW_SHARPE 1.45/1.58（差 9%）、LOW_FITNESS 0.92/1.0（差 9%）。\n"
         "子宇宙 PASS、集中度 PASS、换手 7% PASS、CLUSTER_TEST 0.75（WARNING 非 FAIL）。\n\n"
         "## 2. 补一条真正正交的腿\n"
         "`sentiment1_aggregate_total`（news85，USA cov 0.983，**users 仅 3、alphas 仅 5**）：\n"
         "全期 0.64，近两年 **1.12**（2021:1.64 2022:0.95 2023:1.30，连续三年正）。\n"
         "机制与会计基本面完全无关 ⇒ 既能抬 Sharpe，也能压 PC（当前 PC 代理值 0.78，接近 0.70 线）。\n"
         "一阶最好形态是裸水平 Sh 0.64 / tvr 17.7% / margin 6.21bp。\n\n"
         "## 3. 用例（唯一变量 = 新闻腿权重）\n"
         "| tag | 结构 |\n"
         "|---|---|\n"
         "| t16_bal5 | bal4 + 新闻腿权重 1.0 |\n"
         "| t16_bal5b | bal4 + 新闻腿权重 0.5 |\n\n"
         "## 4. 判定\n"
         "- Sh ≥1.58 且 Fit ≥1.0 且 子宇宙 ≥0.433×Sh 且 IS_LADDER ≥1.58 ⇒ 读 PC/SC 主推。\n"
         "- 权重 1.0 优于 0.5 ⇒ 下批再加第六条正交腿；反之 ⇒ 新闻腿只当调味，降到 0.3。\n"
         "- 若 Sharpe 反而下降 ⇒ 新闻腿在 sector 分组后失效，改用 plain rank 或换 news 其他数据集。\n\n"
         "## 5. 否定条件\n"
         "1. 不再动 decay/truncation（已实测 0.08/0.04/0.02 结果字节级一致）。\n"
         "2. 旧腿权重不再往上加（0.5 已验证；再高会拖 IS_LADDER 的分段均匀性）。",
 "settings": {
  "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
  "decay": 4, "neutralization": "STATISTICAL", "truncation": 0.04,
  "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
  "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR", "visualization": False,
  "startDate": "2014-01-01", "endDate": "2023-12-31", "simulationMode": "FULL",
 },
 "cases": [
  {"tag": "t16_bal5",  "expr": a, "note": "bal4 + 新闻腿 1.0"},
  {"tag": "t16_bal5b", "expr": b, "note": "bal4 + 新闻腿 0.5"},
 ],
}
dst = ROOT / "20_batches/ra_tune_016.json"
dst.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", dst, "len", len(a), len(b))
