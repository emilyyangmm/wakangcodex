# -*- coding: utf-8 -*-
"""给 USA 主计划大批量补字段 —— 目标是「跑不完」，而不是「跑完又停」。

为什么需要
    2026-11-27：USA 计划的 2612 个字段全部开完（cursor 2612/2612），额度却还剩 2983 次，
    程序只能转去跑免费池（出活率极低）。用户要求「补充要非常多，不然总是停掉」。
    实测家底：USA MATRIX 57,356 个字段，已跑 4,620、撞车地图判死 5,440，
    **还剩 25,898 个可用**（cov≥0.9、未跑过、未判死）。一次补 2,000~4,000 足够跑很久。

筛选规则（每条都有依据）
    ① 排除已跑过：三个 smart 计划的 closed + 活跃家族
    ② 排除撞车地图判死：traversed_index 的 best_sharpe < 0.5（逃过 4,591 个字段的重复烧）
    ③ 排除黑名单、model 类（U2）、支撑字段（cap/close/volume 这类当主字段没意义）
    ④ 覆盖率高优先（cov 越大持仓越全，R2/P21 的子宇宙闸越容易过）
    ⑤ alphaCount 甜点区优先：1~50（已被验证有信号但没挖穿）＞ 51~200 ＞ >200 ＞ 0
       —— 依据 P26：alphas=0 的 9 个数据集 380 条模拟最高只有 0.99

排序策略：数据集轮转，避免 analyst15 那种一个库占 1000+ 字段、其他库饿死。

用法
    python tools/gen_bulk_plan.py --limit 3000 --dry-run
    python tools/gen_bulk_plan.py --limit 3000 --emit 30_runs/_bulk_usa_1.json
    python tools/merge_plan.py --name usa_d1_sweet --from 30_runs/_bulk_usa_1.json --source bulk1
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "fields.sqlite"

# 支撑字段：只能当分组/权重轴，当主字段没意义
SUPPORT = {"currency", "country", "exchange", "sector", "industry", "subindustry",
           "market", "cap", "assets", "returns", "close", "volume", "open", "high",
           "low", "vwap", "adv20", "sharesout", "split", "dividend", "adjfactor"}

# model 类：**只禁 model110**（U2，2026-11-27 09:20 用户按课程老师口径修订）。
# 旧口径「名字或类别像 model 都算」已作废 —— 实测 dl_riskfree_returns 平台登记 cat=other，
# model109 是 cat=model 但已放开。按旧正则会把 11,883 个可用字段（model264/techindi_model/
# model10/predictive_starmine…）白白排除，这正是「补了还总是停」的原因之一。
MODEL_BANNED = {"model110"}
import re
MODEL_LIKE = re.compile(r"(model|(^|_)dl(_|$)|cnn|chart|pred|neural|deep|(^|_)ml(_|$))", re.I)


def already_done():
    done = set()
    for run in ("smart_usa_d1_sweet", "smart_usa_d1_ra", "smart_usa_d1_smart",
                "smart_usa_d1_sweet"):
        p = ROOT / "30_runs" / run / "state.json"
        if not p.exists():
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        for v in (d.get("closed") or {}).values():
            if v.get("dataset") and v.get("field"):
                done.add((v["dataset"], v["field"]))
        for f in (d.get("families") or {}).values():
            if f.get("dataset") and f.get("field"):
                done.add((f["dataset"], f["field"]))
        for f in (d.get("free_opened") or []):
            pass
    return done


def dead_fields():
    dead = set()
    idx = ROOT / "foundation" / "traversed_index.tsv"
    if idx.exists():
        with idx.open(encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                try:
                    if float(r.get("best_sharpe") or 0) < 0.5:
                        dead.add((r["dataset"], r["field"]))
                except (TypeError, ValueError):
                    continue
    return dead


def alpha_tier(a):
    if a is None:
        return 4
    if 1 <= a <= 50:
        return 0          # 甜点区
    if 51 <= a <= 200:
        return 1
    if a > 200:
        return 2          # 拥挤，PC 风险
    return 3              # alphas=0，多为死字段


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="USA")
    ap.add_argument("--limit", type=int, default=3000)
    ap.add_argument("--min-cov", type=float, default=0.90)
    ap.add_argument("--max-per-dataset", type=int, default=400,
                    help="单数据集上限，防止 analyst15 那种一个库霸占上千个")
    ap.add_argument("--allow-model", action="store_true", help="允许 model 类（默认禁止，U2）")
    ap.add_argument("--emit", default=None)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    done, dead = already_done(), dead_fields()
    con = sqlite3.connect(DB)
    rows = con.execute(
        "SELECT ds, field, type, cov, alphas, users FROM fields "
        "WHERE region=? AND type='MATRIX' AND cov>=?", (a.region, a.min_cov)).fetchall()
    con.close()

    black = set()
    bl = ROOT / "foundation" / "blacklist.txt"
    if bl.exists():
        black = {l.strip() for l in bl.read_text(encoding="utf-8").splitlines()
                 if l.strip() and not l.startswith("#")}

    by_ds = defaultdict(list)
    skipped = defaultdict(int)
    for ds, f, t, cov, al, us in rows:
        key = (ds, f)
        if key in done:
            skipped["已跑过"] += 1
            continue
        if key in dead:
            skipped["撞车判死"] += 1
            continue
        if f in black:
            skipped["黑名单"] += 1
            continue
        if f in SUPPORT:
            skipped["支撑字段"] += 1
            continue
        # U2（2026-11-27 修订）：只禁 model110，其余 model 库全部放开
        if not a.allow_model and (ds in MODEL_BANNED or ds.lower() in MODEL_BANNED):
            skipped["model110禁"] += 1
            continue
        by_ds[ds].append({"dataset": ds, "field": f, "type": t, "cov": cov,
                          "alphas": al or 0, "users": us or 0})

    # 每个数据集内部排序：甜点区 → 高覆盖 → 冷门
    for ds, fs in by_ds.items():
        fs.sort(key=lambda x: (alpha_tier(x["alphas"]), -x["cov"], x["alphas"], x["field"]))
        del fs[a.max_per_dataset:]

    # 数据集轮转（大库、好库优先拿配额，但每个库轮流取一个）
    picked = []
    order = sorted(by_ds, key=lambda d: -len(by_ds[d]))
    while len(picked) < a.limit and any(by_ds[d] for d in order):
        for ds in order:
            if not by_ds[ds]:
                continue
            picked.append(by_ds[ds].pop(0))
            if len(picked) >= a.limit:
                break

    print(f"候选池：{sum(len(v) for v in by_ds.values()) + len(picked)} 个可用字段")
    print(f"排除统计：{dict(skipped)}")
    print(f"选出 {len(picked)} 个，覆盖 {len({p['dataset'] for p in picked})} 个数据集")
    from collections import Counter
    print("  前 10 个数据集:", Counter(p["dataset"] for p in picked).most_common(10))
    print("  alpha 分档:", Counter(alpha_tier(p["alphas"]) for p in picked).most_common())
    print("\n前 10 个字段：")
    for p in picked[:10]:
        print(f"  {p['dataset']:22s} {p['field'][:44]:44s} a={p['alphas']:5d} cov={p['cov']:.2f}")

    if a.emit:
        out = Path(a.emit) if Path(a.emit).is_absolute() else ROOT / a.emit
        out.write_text(json.dumps({"op": "add_fields", "source": "bulk",
                                   "fields": [{k: p[k] for k in
                                               ("dataset", "field", "type", "alphas", "users", "cov")}
                                              for p in picked]},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写出 {out}")
    if a.dry_run:
        print("\n(dry-run，未写文件)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
