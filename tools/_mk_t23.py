# -*- coding: utf-8 -*-
"""ra_tune_023：跨库不再用 +，改成「价值核心 × 质量条件」的乘法交互。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def x(f):
    return f"winsorize(ts_backfill({f},120),std=4)"


def c(f, grp, inner=None, w=1.0):
    """单条腿，居中到 [-0.5,0.5]，保证不同算子输出量纲一致。"""
    src = inner or x(f)
    body = f"(group_rank({src},{grp})-0.5)"
    return body if w == 1.0 else f"{w}*{body}"


# 核心（fundamental23，单库内部 + 允许）：留存收益水平 + 慢趋势
CORE = c("retained_earnings_3", "sector") + " + " + c("retained_earnings_3", "sector",
                                                      inner=f"ts_delta({x('retained_earnings_3')},22)", w=0.3)
def r(f, grp, inner=None):
    """条件腿必须落在 [0,1]：乘法倍数不能为负，否则高质量的名字会被翻成反向。"""
    return f"group_rank({inner or x(f)},{grp})"


# 质量条件（ai_equity_alpha，单库内部 + 允许）：分析师覆盖 / 现金流稳定 / 商业模式波动（反向）
QUAL = ("(" + r("analyst_coverage_depth", "sector", inner=f"ts_ir({x('analyst_coverage_depth')},250)")
        + " + " + r("cashflow_stability_score", "sector")
        + " + " + r("business_model_volatility_metric", "sector", inner=f"-ts_std_dev({x('business_model_volatility_metric')},120)")
        + ")/3")
# 预期条件（analyst_consensus，单库）
CONS = r("mean_estimate_fxadj_revenue_annual12_tribes", "subindustry")

A = f"({CORE}) * (0.4 + {QUAL})"
B = f"({CORE}) * (0.4 + {QUAL}) * (0.6 + {CONS})"

NOTE = "\n".join([
    "【跨库不再相加：价值核心 × 质量条件 的乘法交互】",
    "",
    "## 1. 先量了一下「纯单库」到底能做到多少",
    "ra_tune_022 用 fundamental23 单库、4 条腿、4 种算子（ts_zscore / ts_rank / ts_quantile / -ts_std_dev）：",
    "| case | Sh | Fit | tvr |",
    "|---|---:|---:|---|",
    "| t22_f23a 位置类 | 0.84 | 0.33 | 5.4% |",
    "| t22_f23b 变化类 | 0.83 | 0.32 | 6.2% |",
    "两条几乎一样，而且都等于 `retained_earnings_3` 单腿的 0.85 —— **说明另外 3 个字段净贡献≈0**。",
    "结论：fundamental23 目前只找到 1 个有信号的字段，纯单库到不了 1.58。",
    "位置类与变化类打平，也否掉了我上一批「季度字段只吃位置不吃变化」的猜测。",
    "",
    "## 2. 所以跨库必须用，但不用 +",
    "按你的要求：单库内部相加可以，跨库不加。改成**乘法交互**——",
    "价值核心决定方向与权重，质量分数只做「放大器/衰减器」：",
    "`alpha = 价值核心 × (0.4 + 质量分数)`",
    "质量分数用**未居中**的 group_rank（0~1），所以倍数恒为正、落在 0.4~1.4；\n质量为 0 的名字不是被剔除，而是被压到 0.4 倍，广度不会塌。\n（居中到 -0.5~0.5 会让倍数变负、把低质量名字翻成反向 —— 这是乘法交互最容易写错的地方。）",
    "",
    "## 3. 结构",
    "| 块 | 数据集 | 内容 |",
    "|---|---|---|",
    "| 核心 | fundamental23 | `retained_earnings_3` 水平 + 0.3×22日慢趋势（已验证形态） |",
    "| 质量 | ai_equity_alpha | `analyst_coverage_depth`(ts_ir) + `cashflow_stability_score` + `business_model_volatility_metric`(-ts_std) 三者均值 |",
    "| 预期 | analyst_consensus | `revenue_annual12_tribes` 水平（只用在 case B） |",
    "",
    "每个块内部是同一数据集，用 `+`；块与块之间只用 `*`。",
    "",
    "## 4. 用例",
    "| tag | 结构 |",
    "|---|---|",
    "| t23_qvalue | 核心 × (0.4 + 质量) |",
    "| t23_qvalue3 | 核心 × (0.4 + 质量) × (0.6 + 预期) |",
    "",
    "## 5. 判定",
    "- Sh ≥1.58 且 Fit ≥1.0 且 子宇宙 ≥0.433×Sh 且 IS_LADDER ≥2.02 ⇒ 读 PC 主推。",
    "- 乘法会比加法更集中（只在两头都高的名字上重仓），重点盯 CONCENTRATED_WEIGHT 与子宇宙。",
    "- 若 Sh 掉到 1.0 以下 ⇒ 乘法交互压不住，跨库这条路只能回到加法，需要你重新裁定。",
    "- 若 case B 明显优于 A ⇒ 预期块是有效放大器，后续把预期块也做成乘法链。",
    "",
    "## 6. 否定条件",
    "1. 不再跨库用 `+`。",
    "2. 不在 fundamental23 里继续找第 2、3 个字段（4 条腿实测净贡献 0，性价比太低）。",
])

spec = {
    "tag": "ra_tune_023",
    "note": NOTE,
    "settings": {
        "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
        "decay": 4, "neutralization": "STATISTICAL", "truncation": 0.04,
        "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
        "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR", "visualization": False,
        "startDate": "2014-01-01", "endDate": "2023-12-31", "simulationMode": "FULL",
    },
    "cases": [
        {"tag": "t23_qvalue", "expr": A, "note": "核心 × (0.4+质量)"},
        {"tag": "t23_qvalue3", "expr": B, "note": "核心 × (0.4+质量) × (0.6+预期)"},
    ],
}
dst = ROOT / "20_batches/ra_tune_023.json"
dst.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
print("wrote", dst, "| lenA", len(A), "lenB", len(B))
print("括号平衡", A.count("(") - A.count(")"), B.count("(") - B.count(")"))
