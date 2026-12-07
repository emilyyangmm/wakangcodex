# -*- coding: utf-8 -*-
"""ASI/D1 Power Pool 的 Path B 选字段器（按官方 Workshop 03 执行）。

为什么要有这个
    之前 ASI 靠 port_to_asi 搬到 USA 跑出来的 alpha，实测 67 条提交检查里
    LOW_ASI_JPN_SHARPE **一次都没过**（中位 0.40 / 最高 0.98，门槛 1.0），
    搬来的字段大多是 intraday_pv_feats / analyst_consensus / other455 ——
    这些要么是美股微结构、要么是币种代码类元数据，在日本根本没有信号。
    Workshop 03 §05 的原话：「if a field has sparse Japan coverage,
    switch to higher-JPN-coverage datasets」。

    ⇒ 改成 Path B：直接从官方点名的「高日本覆盖」库里选字段，配官方给的紧凑模板
      （≤8 算子 / ≤3 字段），用 ASI 自己的设置跑。

官方高日本覆盖数据集（Workshop 03 §02，Consultant Account Verified）
    fundamental23  Fundamental 1.1x  56,524 Alphas  cov 0.75
    fundamental17  Fundamental 1.1x  32,936 Alphas  cov 0.77
    analyst69      Analyst     1.5x  28,058 Alphas  cov 0.82   ← ASI 最高倍率
    model26        Model       1.3x  61,998 Alphas  cov 0.71
    model138       Model       1.3x  13,943 Alphas  cov 0.87   （全 VECTOR）
    shortinterest3 Short Int.  1.3x   2,656 Alphas              （日本/台湾/韩国强）
    model77        Model 1.3x（日本 value）、model25（HKG/ASI）、model38（Growth Valuation）

应当回避
    analyst15   USA cov 0.99 → ASI 0.39（官方点名覆盖崩）
    earnings6   USA cov 0.99 → ASI 0.46
    币种/代码/日期类元数据字段：在美国的 Sharpe 多来自「预测被更新」事件，搬日本必挂

用法
    python tools/asi_path_b.py --dry-run
    python tools/asi_path_b.py --emit 30_runs/_asi_pathb.json
    python tools/merge_plan.py --name asi_pp --from 30_runs/_asi_pathb.json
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

# Workshop 03 §02 的官方高日本覆盖名单 + 官方给的倍率（1.5x 最高，优先）
OFFICIAL_DATASETS = {
    "analyst69": 1.5,        # 最高倍率，且 cov 0.88 实测最好
    "fundamental23": 1.1,
    "fundamental17": 1.1,
    "model26": 1.3,
    "model138": 1.3,
    "shortinterest3": 1.3,
    "model25": 1.3,          # HKG / ASI
    "model38": 1.3,          # Growth Valuation
    "model77": 1.3,          # 日本 value
    "imbalance5": 1.0,
}
# 官方点名「ASI 覆盖崩」的库，必须排除
BAD_DATASETS = {"analyst15", "earnings6"}

# 元数据脏字段：在 ASI 日本必挂（L11：币种代码 / 日期 / 标记类）
# 2026-11-27 实测：analyst69 的 305 个 MATRIX 字段里有 146 个是这类
# （anl69_aeps_best_crncy_iso / *_expected_report_time / *_fiscal_qtr_period …），
# 它们的美国 Sharpe 多来自「预测被更新」这个事件，搬到日本必挂 —— 这正是 JPN 67 连挂的主因之一。
META_TOKENS = ("currency", "crncy", "iso", "code", "flag", "date", "dt",
               "time", "status", "type", "typ", "id_", "identifier", "ticker",
               "isin", "cusip", "report_", "fiscal", "period_end", "qtr",
               "exchange_code", "name")

# Workshop 03 §03 的官方模板（都是 ≤8 算子 / ≤3 字段）
# {f} = 主字段，{p} = 配对字段（可选）
TEMPLATES = (
    # Template 3：分析师修正动量（3 算子 1 字段）—— analyst69 最高倍率首选
    ("tmpl3_revision", "group_rank(ts_rank(ts_delta({f},20),120),country)"),
    # Template 1：盈利能力效率（4 算子 2 字段）—— 需同库配对的分子分母
    ("tmpl1_ratio_trend", "group_rank(ts_delta(ts_zscore(divide({f},{p}),252),252),country)"),
    # Template 2：双 country z-score（Robust 友好，5 算子 1 字段）
    ("tmpl2_double_cz", "winsorize(group_zscore(ts_rank(group_zscore(ts_backfill({f},252),country),20),country),std=4)"),
    # 扩展：短兴趣 + 凸性形变（Robust 友好）
    ("tmpl_short_conv", "group_rank(signed_power(ts_rank(ts_delta({f},20),120),1.5),country)"),
)

SUPPORT = {"currency", "country", "exchange", "sector", "industry", "subindustry",
           "market", "cap", "assets", "returns", "close", "volume", "open", "high",
           "low", "vwap", "adv20", "sharesout", "split", "dividend"}


def is_meta(field):
    """元数据脏字段判断：按【下划线分词】匹配，避免 typ 误伤类型词、
    也避免 report 误伤「报表」语义字段。宁可留少量噪音，不可把真信号滤掉。"""
    low = (field or "").lower()
    toks = set(low.split("_"))
    for t in META_TOKENS:
        if "_" in t or t in ("dt", "qtr", "type", "typ", "time", "date", "code", "name"):
            # 短词必须整 token 命中：dt/qtr/type/time/date/code/name
            if t in toks:
                return True
        elif t in low:
            return True
    return False


def load_pool(region="ASI", min_cov=0.6):
    """从本地库取官方高覆盖库的字段，按数据集分组。"""
    con = sqlite3.connect(DB)
    names = tuple(OFFICIAL_DATASETS)
    ph = ",".join("?" * len(names))
    rows = con.execute(
        f"SELECT ds, field, type, cov, alphas, users FROM fields "
        f"WHERE region=? AND type='MATRIX' AND ds IN ({ph})", (region, *names)).fetchall()
    con.close()
    by_ds = {}
    for ds, f, t, cov, al, us in rows:
        if ds in BAD_DATASETS or is_meta(f) or f in SUPPORT:
            continue
        if (cov or 0) < min_cov:
            continue
        by_ds.setdefault(ds, []).append(
            {"dataset": ds, "field": f, "type": t, "cov": cov,
             "alphas": al or 0, "users": us or 0, "category": "asi_pathb"})
    return by_ds


def find_denominator(field, pool):
    """Template 1 需要同库的分子/分母。只在字段名有明显尺度关系时配。"""
    low = field.lower()
    for num, den in (("ebit", "assets"), ("sales", "assets"), ("revenue", "assets"),
                     ("netprofit", "assets"), ("profit", "assets"), ("ebitda", "assets"),
                     ("cashflow", "assets"), ("capex", "assets")):
        if num in low:
            for cand in pool:
                if den in cand["field"].lower() and cand["field"] != field:
                    return cand
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="ASI")
    ap.add_argument("--min-cov", type=float, default=0.6,
                    help="最小覆盖率（官方给 fundamental23 0.75 / model26 0.71，所以门槛不能设 0.85）")
    ap.add_argument("--limit", type=int, default=400)
    ap.add_argument("--min-alphas", type=int, default=1,
                    help="alphaCount 下限；0 多是死字段（P26）")
    ap.add_argument("--emit", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    pool = load_pool(a.region, a.min_cov)
    print(f"官方高日本覆盖库在 {a.region} 的可用 MATRIX 字段：")
    for ds, fs in sorted(pool.items(), key=lambda kv: -OFFICIAL_DATASETS.get(kv[0], 0)):
        mult = OFFICIAL_DATASETS.get(ds, 1.0)
        print(f"  {ds:16s} {len(fs):4d} 个  （官方倍率 {mult}x）")

    picked = []
    # 按官方倍率降序处理：analyst69 (1.5x) 优先
    for ds, fs in sorted(pool.items(), key=lambda kv: -OFFICIAL_DATASETS.get(kv[0], 0)):
        # 甜点区优先：alphas 1~50 已被验证有信号但没被挖穿
        fs = [f for f in fs if f["alphas"] >= a.min_alphas]
        fs.sort(key=lambda x: (0 if 1 <= x["alphas"] <= 50 else 1 if x["alphas"] <= 200 else 2,
                               -x["cov"], x["alphas"], x["field"]))
        for item in fs[: max(20, a.limit // max(1, len(pool)))]:
            den = find_denominator(item["field"], fs)
            tmpl = "tmpl1_ratio_trend" if den else "tmpl3_revision"
            picked.append({**item, "template": tmpl,
                           "denominator": den["field"] if den else None})
    picked = picked[: a.limit]

    import collections
    print(f"\n选出 {len(picked)} 个字段")
    print("  按数据集:", collections.Counter(p["dataset"] for p in picked).most_common())
    print("  按模板:", collections.Counter(p["template"] for p in picked).most_common())
    print("\n前 12 个（会套的模板）：")
    for p in picked[:12]:
        d = f" / {p['denominator']}" if p["denominator"] else ""
        print(f"  {p['dataset']:15s} {p['field'][:42]:42s}{d[:26]:26s} {p['template']}")

    payload = [{"dataset": p["dataset"], "field": p["field"], "type": p["type"],
                "alphas": p["alphas"], "users": p["users"], "cov": p["cov"],
                "category": p.get("category")} for p in picked]
    if a.emit:
        out = Path(a.emit) if Path(a.emit).is_absolute() else ROOT / a.emit
        out.write_text(json.dumps({"op": "add_fields", "source": "asi_pathb",
                                   "fields": payload}, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        print(f"\n写出 {out}")
    if a.dry_run:
        print("\n(dry-run，未写文件)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
