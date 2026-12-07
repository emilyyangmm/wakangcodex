# -*- coding: utf-8 -*-
"""救子宇宙闸：给 U29 高分候选加「大票信息腿」（记忆 sub-universe-sharpe-is-ratio 的正解）。

问题
    `np6wL1k8`（Sh 2.48 / Fit 1.82，硬项 7 项全过）只挂 SUB_UNIVERSE：
    子宇宙 0.80 < 门槛 1.07（= 主夏普 × 0.4315）。
    🔴 这是**比值闸**，不是绝对值：抬主夏普会把它推得更远（记录在
    [[sub-universe-sharpe-is-ratio]]：主 2.39→2.88 时 ratio 0.418→0.326）。

已验证的正解（2026-10-17 第十六波实测）
    两腿 x-mkt              sh 2.39  fit 2.00  sub 1.00  ratio 0.418  FAIL
    三腿 + fund_flow_prediction_metric_10
                           sh 3.11  fit 2.64  sub 1.49  ratio 0.479  PASS
    ⇒ **加一条「在大票上有独立信息」的腿**，同时抬分子（sub）和主夏普，
      比值反而上升。注意：同一波 10 条腿里 8 条挂在同一道闸，
      **随便加腿不行，腿必须真的是大票信息源**。

两条实验线
    A. 换主宇宙 TOP1000（记忆实测 ratio 可到 0.848；收窄主宇宙 ⇒ 主夏普降 ⇒ 比值升）
    B. 加腿：主字段 + 大票信息字段（fund_flow / 流动性 / 机构持仓类），
       用 add(...,filter=true) 避免 NaN 传染（P35：filter=false 是隐式 AND）

用法
    python tools/gen_subuniv_fix.py --main pure_alpha_generation_metric_4 --dry-run
    python tools/gen_subuniv_fix.py --main pure_alpha_generation_metric_4 --emit 20_batches/fix_sub_np6w.json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import smart_policy as P  # noqa: E402

DB = ROOT / "foundation" / "fields.sqlite"

# 大票信息腿候选：记忆已验证 fund_flow_prediction_metric_10 有效；
# 其余是同一语义族（资金流 / 流动性 / 机构），按 alphas 降序取。
BIG_CAP_TOKENS = ("fund_flow", "liquidity", "institutional", "market_cap",
                  "cashflow_stability", "free_cashflow", "volume")


def fetch_type(field):
    con = sqlite3.connect(DB)
    r = con.execute("SELECT type FROM fields WHERE region='USA' AND field=? LIMIT 1",
                    (field,)).fetchone()
    con.close()
    return r[0] if r else "MATRIX"


def wrap(f, t):
    return f"vec_avg({f})" if (t or "").upper() == "VECTOR" else f


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--main", default="pure_alpha_generation_metric_4")
    ap.add_argument("--dataset", default="ai_equity_alpha")
    ap.add_argument("--emit", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    con = sqlite3.connect(DB)
    cands = con.execute(
        "SELECT field, type, alphas, cov FROM fields WHERE region='USA' AND ds=? "
        "AND field != ? AND (type IN ('MATRIX','VECTOR'))", (a.dataset, a.main)).fetchall()
    con.close()
    legs = [c for c in cands if any(t in c[0].lower() for t in BIG_CAP_TOKENS)]
    legs.sort(key=lambda x: (-(x[2] or 0), x[0]))
    legs = legs[:8]

    mt = fetch_type(a.main)
    main_expr = f"group_rank(ts_delta({wrap(a.main, mt)},20),subindustry)"

    cases = []
    # 实验 A：换主宇宙（记忆：TOP1000 ratio 可到 0.848）
    for uni in ("TOP1000", "TOP500", "TOP200"):
        cases.append({"tag": f"A_{uni}", "expr": main_expr, "universe": uni,
                      "note": f"换主宇宙 {uni}：收窄主宇宙抑主夏普、抬比值（记忆实测 TOP1000 ratio 0.848）"})

    # 实验 B：加一条大票信息腿。
    # 结构：add(两条腿) 后再统一套一次 group_rank —— 不要每条腿各自 group_rank 再 group_rank，
    # 那样是三层分组（8 算子封顶，且 U29 明确 group_zscore/group_rank 不能靠换皮堆广度）。
    # 两条腿先各自 ts_delta 到同一量纲，add 后统一在 subindustry 内排序。
    for leg, lt, al, cov in legs:
        expr = (f"group_rank(add(ts_delta({wrap(a.main, mt)},20),"
                f"ts_delta({wrap(leg, lt)},20)),subindustry)")
        if not P.pp_ok(expr):
            continue
        cases.append({"tag": f"B_{leg[:24]}", "expr": expr, "universe": "TOP3000",
                      "note": f"加大票信息腿 {leg}（a={al} cov={cov}）；add 后统一 group_rank"})

    # 实验 C：两条腿先 rank 归一再加（U27③「每条腿归一到 0~1 再 add」）。
    # 注意这里 rank 在 group_rank 之前，总共仍是 2 次 rank + 2 次 ts_delta + 1 次 group_rank = 5。
    for leg, lt, al, cov in legs[:4]:
        expr = (f"group_rank(add(rank(ts_delta({wrap(a.main, mt)},20)),"
                f"rank(ts_delta({wrap(leg, lt)},20))),subindustry)")
        if not P.pp_ok(expr):
            continue
        cases.append({"tag": f"C_{leg[:24]}", "expr": expr, "universe": "TOP3000",
                      "note": f"两条腿各自 rank 归一再加 {leg}"})

    print(f"主腿: {a.main} ({mt})")
    print(f"大票信息腿候选: {[(l[0], l[2]) for l in legs]}")
    print(f"生成 {len(cases)} 条实验。\n")
    for c in cases:
        print(f"  [{c['tag'][:26]:26s}] {c['universe']:9s} ops={P.count_ops(c['expr'])}")
        print(f"      {c['expr'][:130]}")

    if a.emit:
        out = Path(a.emit) if Path(a.emit).is_absolute() else ROOT / a.emit
        fields = sorted({a.main} | {l[0] for l in legs})
        out.write_text(json.dumps({
            "tag": "fix_sub", "research_id": "R20261127_030",
            "note": "救子宇宙闸：A 换主宇宙 / B 加大票信息腿 / C 两条腿 rank 归一再加。",
            "region": "USA", "universe": "TOP3000", "delay": 1,
            "allow_same_expr": True, "strict_single_dataset": a.dataset == "ai_equity_alpha",
            "fields": fields,
            "settings": {"instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000",
                         "delay": 1, "decay": 8, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
                         "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
                         "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
                         "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
                         "simulationMode": "FULL"},
            "target": {"channel": "REGULAR", "sharpe_min": 1.58, "fitness_min": 1.0,
                       "tvr_range": [0.15, 0.30]},
            "cases": cases}, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写出 {out}")
    if a.dry_run:
        print("\n(dry-run)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
