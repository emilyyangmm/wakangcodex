# -*- coding: utf-8 -*-
"""ra_tune_022：单一数据集（fundamental23）多腿 + 多样化算子，不再跨库相加。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def x(f):
    return f"winsorize(ts_backfill({f},120),std=4)"


def leg(inner, grp):
    """统一输出量纲：group_rank(...) 落在 [0,1]，减 0.5 变成 [-0.5,0.5] 的多空对称信号。
    这样换算子只换「怎么提取信号」，不会因为某个算子输出 ±3、另一个输出 0~1 而互相压掉。"""
    return f"(group_rank({inner},{grp})-0.5)"


A = " + ".join([
    leg(f"ts_zscore({x('retained_earnings_3')},250)", "sector"),
    leg(f"ts_rank({x('net_income_current_2')},250)", "industry"),
    leg(f"ts_quantile({x('long_term_debt_total_2')},250)", "subindustry"),
    leg(f"-ts_std_dev({x('intangible_assets_net_2')},120)", "sector"),
])
B = " + ".join([
    leg(f"ts_delta({x('retained_earnings_3')},66)", "sector"),
    leg(f"ts_av_diff({x('financing_cashflow_net')},120)", "industry"),
    leg(f"ts_ir({x('dividends_withheld_settled')},250)", "subindustry"),
    leg(f"-ts_std_dev({x('deferred_compensation_granted')},250)", "sector"),
])

NOTE = "\n".join([
    "【单一数据集 + 多样化算子：不再跨库相加】",
    "",
    "## 1. 为什么要改",
    "`foundation/alpha_types.md` L60：「官方设计逻辑：单一数据集字段类型统一 ⇒ 降低混信号风险",
    "⇒ OS 更稳 ⇒ 提升 VF」。前面几条 1.4~1.7 的候选是 3 个数据集用 `+` 拼起来的，",
    "按官方口径属于混信号，OS 稳定性与 VF 都会吃亏。本批改成**只用 fundamental23**。",
    "",
    "## 2. 算子换血（原来只有 group_rank / winsorize / ts_backfill / ts_delta / ts_rank / rank）",
    "| 用途 | 旧 | 新 |",
    "|---|---|---|",
    "| 相对自身历史位置 | — | `ts_zscore(x,d)` |",
    "| 历史分位 | `ts_rank` | `ts_rank` + `ts_quantile`（高斯化） |",
    "| 偏离自身均值 | — | `ts_av_diff(x,d)` |",
    "| 信息比（均值/波动） | — | `ts_ir(x,d)` |",
    "| 稳定性 | `-ts_std_dev` | `-ts_std_dev`（保留，已验证有效） |",
    "| 变化 | `ts_delta(x,22)` | `ts_delta(x,66)` |",
    "",
    "**量纲统一**：每条腿都写成 `group_rank(...,组)-0.5`，输出落在 [-0.5, 0.5]。",
    "以前直接把 rank（0~1）和 zscore（±3）相加，zscore 那条会压掉其余腿，这是隐性错误。",
    "分组也在 sector / industry / subindustry 之间轮换，让四条腿的残差结构不完全相同。",
    "",
    "## 3. 字段（全部 fundamental23 / USA / MATRIX / cov≥0.96，已逐个过 query.py field）",
    "`retained_earnings_3`（唯一已知近两年为正的字段，两条 case 都保留它压舱）",
    "`net_income_current_2`、`long_term_debt_total_2`、`intangible_assets_net_2`、",
    "`financing_cashflow_net`、`dividends_withheld_settled`、`deferred_compensation_granted`",
    "",
    "## 4. 用例",
    "| tag | 主题 | 四条腿 |",
    "|---|---|---|",
    "| t22_f23a | 位置/水平类 | ts_zscore(RE) + ts_rank(NIC) + ts_quantile(LTD) + -ts_std(INTG) |",
    "| t22_f23b | 变化/稳定类 | ts_delta(RE,66) + ts_av_diff(FCF) + ts_ir(DWS) + -ts_std(DCG) |",
    "",
    "## 5. 判定",
    "- 单库 ⇒ 免 IS_LADDER，只考 **2Y**（门槛 1.58）。RE 近两年 2.49，其余字段未知，是本批最大风险。",
    "- Sh ≥1.58 且 Fit ≥1.0 且 2Y ≥1.58 且 子宇宙 ≥0.433×Sh ⇒ 读 PC 主推。",
    "- 若两条都 <1.0 ⇒ 说明这几个字段本身没信号，不是算子问题，换字段不换算子。",
    "- 若 A 明显优于 B ⇒ 季度基本面字段吃「位置」不吃「变化」（与 retained_earnings_3 一阶",
    "  ts_delta −0.4 / rank 0.54 的结论一致），后续只用位置类算子。",
    "",
    "## 6. 否定条件",
    "1. 不再用 `+` 拼多个数据集（用户 2026-11-24 明确要求；官方也这么说）。",
    "2. 不把输出量纲不同的算子直接相加。",
    "3. 不动 decay/truncation。",
])

spec = {
    "tag": "ra_tune_022",
    "note": NOTE,
    "settings": {
        "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
        "decay": 4, "neutralization": "STATISTICAL", "truncation": 0.04,
        "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
        "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR", "visualization": False,
        "startDate": "2014-01-01", "endDate": "2023-12-31", "simulationMode": "FULL",
    },
    "cases": [
        {"tag": "t22_f23a", "expr": A, "note": "位置类四腿"},
        {"tag": "t22_f23b", "expr": B, "note": "变化类四腿"},
    ],
}
dst = ROOT / "20_batches/ra_tune_022.json"
dst.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", dst, "| lenA", len(A), "lenB", len(B))
