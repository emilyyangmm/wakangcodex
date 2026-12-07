# -*- coding: utf-8 -*-
"""按 U29 的已验证形态，在美国已验证库里换字段批量生成（A 线）。

依据（总纲 U29，2026-11-27 15:40 实测 12 条）
    ① USA 的正解形态 = 「慢变量长窗口变化率」单腿 3 算子：
          group_rank(ts_delta(vec_avg(<基本面评分字段>), 20), subindustry)
       实测 6 个新字段里 4 条过 1.58，最高 Sh 2.70 / Fit 1.94 / 换手 15.19% / margin 10.3bp /
       零 FAIL / 主题 ×3.46（`78Ggvp7O`）。
    ② `group_zscore` 不能替代 `group_rank`（0.47 vs 2.70）—— 不要换。
    ③ 窗口 win10/win20/win40：win10 换手 19.2% 但 SC 0.725 撞已提交；
       **win20 换手 15.19% 贴 theme 下沿、SC 0.675 最干净** ⇒ 默认 20。
    ④ USA 不要铺空白高覆盖库（chart_return_model / global_seasonal_model /
       dl_riskfree_returns 三批全灭）。正路是在已验证的 `ai_equity_alpha` 换字段。

为什么 `vec_avg` 包一层
    这批字段在平台上很多登记为 VECTOR（[[field-type-varies-by-region]]），
    对 MATRIX 套 vec_avg 会**静默 FAIL**（白烧配额）。所以这里按字段实际类型决定：
    VECTOR 才加 vec_avg，MATRIX 直接裸用。

用法
    python tools/gen_u29_batch.py --dataset ai_equity_alpha --windows 20 --dry-run
    python tools/gen_u29_batch.py --dataset ai_equity_alpha --windows 10,20,40 --emit 30_runs/_u29.json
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

# U29 实测过的「已验证库」，按优先级
VERIFIED_DATASETS = ("ai_equity_alpha",)

# U29 的形态。{w} = 处理过类型的字段表达式
SHAPES = (
    # 主形态（78Ggvp7O 用的就是这条）
    ("u29_delta{w}", "group_rank(ts_delta({f},W),subindustry)"),
)


def wrap(field, ftype):
    """按真实类型决定要不要 vec_avg（MATRIX 套 vec_avg 会静默 FAIL）。"""
    return f"vec_avg({field})" if (ftype or "").upper() == "VECTOR" else field


def already_done(datasets):
    done = set()
    for run in ("smart_usa_d1_sweet", "smart_usa_d1_ra", "smart_usa_d1_smart"):
        p = ROOT / "30_runs" / run / "state.json"
        if not p.exists():
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        for v in (d.get("closed") or {}).values():
            if v.get("dataset") in datasets and v.get("field"):
                done.add((v["dataset"], v["field"]))
        for f in (d.get("families") or {}).values():
            if f.get("dataset") in datasets and f.get("field"):
                done.add((f["dataset"], f["field"]))
    return done


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="ai_equity_alpha")
    ap.add_argument("--region", default="USA")
    ap.add_argument("--windows", default="20", help="逗号分隔；U29 说 win20 最干净（换手 15.19%、SC 0.675）")
    ap.add_argument("--min-alphas", type=int, default=1, help="alphaCount 下限（0 多半是死字段，P26）")
    ap.add_argument("--max-fields", type=int, default=300)
    ap.add_argument("--emit", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    wins = [int(x) for x in a.windows.split(",") if x.strip()]
    con = sqlite3.connect(DB)
    rows = con.execute(
        "SELECT field, type, cov, alphas, users FROM fields "
        "WHERE region=? AND ds=? AND type IN ('MATRIX','VECTOR')", (a.region, a.dataset)).fetchall()
    con.close()
    done = already_done({a.dataset})

    cands = []
    for f, t, cov, al, us in rows:
        if (a.dataset, f) in done:
            continue
        if (al or 0) < a.min_alphas:
            continue
        cands.append({"field": f, "type": t, "cov": cov, "alphas": al or 0, "users": us or 0})
    # 甜点区优先（U29：143 个 alphas 5~60 是富矿）
    cands.sort(key=lambda x: (0 if 5 <= x["alphas"] <= 60 else 1 if 1 <= x["alphas"] < 5 else 2,
                              -x["cov"], x["alphas"], x["field"]))
    cands = cands[: a.max_fields]

    cases = []
    for c in cands:
        inner = wrap(c["field"], c["type"])
        for w_ in wins:
            expr = f"group_rank(ts_delta({inner},{w_}),subindustry)"
            if not P.pp_ok(expr):
                continue
            cases.append({"dataset": a.dataset, "field": c["field"], "type": c["type"],
                          "expr": expr, "window": w_, "alphas": c["alphas"],
                          "mechanism": f"u29_delta{w_}"})

    print(f"{a.dataset}: 全库 {len(rows)} 字段，未跑过且 alphas>={a.min_alphas} 的 {len(cands)} 个")
    print(f"生成 {len(cases)} 条（窗口 {wins}）")
    from collections import Counter
    print("  字段类型:", Counter(c["type"] for c in cases).most_common())
    print(f"  算子数: {P.count_ops(cases[0]['expr']) if cases else 0}  字段数: {P.count_fields(cases[0]['expr']) if cases else 0}")
    print("\n前 10 条：")
    for c in cases[:10]:
        print(f"  {c['field'][:46]:46s} a={c['alphas']:3d}  {c['expr'][:110]}")

    if a.emit:
        out = Path(a.emit) if Path(a.emit).is_absolute() else ROOT / a.emit
        settings = {"instrumentType": "EQUITY", "region": a.region, "universe": "TOP3000",
                    "delay": 1, "decay": 8, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
                    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
                    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
                    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
                    "simulationMode": "FULL"}
        # run.py 的 preflight 要求 spec 有 fields 列表（逐字段查平台存在性），
        # 以及 cases 里每条带 expr。缺了会 KeyError: 'fields'。
        fields = sorted({c["field"] for c in cases})
        out.write_text(json.dumps({
            "tag": "u29_fields", "research_id": "R20261127_029",
            "note": "U29 形态：group_rank(ts_delta(<字段>,20),subindustry)，单腿 3 算子。"
                    "依据 U29 实测（ai_equity_alpha 6 个新字段 4 条过 1.58，最高 2.70/1.94/15.19%）。",
            "region": a.region, "universe": "TOP3000", "delay": 1,
            "allow_same_expr": True, "strict_single_dataset": True,
            "fields": fields, "settings": settings,
            "target": {"channel": "REGULAR", "sharpe_min": 1.58, "fitness_min": 1.0,
                       "tvr_range": [0.15, 0.30]},
            "cases": [{"tag": f"u{i+1}", "expr": c["expr"],
                       "note": f"{c['field']} · U29 win{c['window']} · a={c['alphas']}"}
                      for i, c in enumerate(cases)]},
            ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写出 {out}")
    if a.dry_run:
        print("\n(dry-run，未写文件)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
