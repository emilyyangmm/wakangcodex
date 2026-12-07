# -*- coding: utf-8 -*-
"""给 USA 主线补一批「有反义配对」的字段，让双字段 L0 真正被触发。

为什么需要这个
    2026-11-26 给回测器加了同数据集双字段构造（pair_spread / surprise / dispersion），
    但跑起来发现一条都没触发 —— 计划里的字段反义对太少（analyst15 一个数据集占 1023 个字段，
    而它几乎没有 bull/bear、call/put 这类配对）。
    ⇒ 要让双字段生效，必须在【计划层面】优先挑有配对的字段。

选字段规则
    ① 必须在配对的「富矿」数据集里（intraday_pv_feats 346 对 / mmp_nlp_sentiment 319 /
       analyst_revision_horizons 297 / option_horizon_decomp 219 / pattern_scores 221 …）
    ② 字段本身能配到一个同数据集、同 MATRIX、cov>=0.85 的对手
    ③ 排除：已测过（sweet+ra 的 closed）、撞车地图判死（best_sharpe<0.5）、黑名单、
       model 类数据集（U2）、支撑字段（cap/close/volume 这类）
    ④ 按 alphas 升序（冷门优先）与配对质量排序

产出
    一段 JSON 喂给回测器的 add_fields 指令：
      .\\py.cmd tools\\smart_ai.py add '{"op":"add_fields","fields":[...]}'  --name usa_d1_sweet
    或者 --emit 到一个文件，再用 smart_ai.py 读。

用法
    python tools/gen_pair_plan.py --region USA --limit 300 --dry-run
    python tools/gen_pair_plan.py --region USA --limit 300 --emit 30_runs/_pair_fields_usa.json
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import smart_policy as P  # noqa: E402

DB = ROOT / "foundation" / "fields.sqlite"

# 已证明反义对密度最高的数据集（2026-11-26 实测，括号内是「可配对字段数/总字段数」）
PAIR_RICH = (
    "intraday_pv_feats",          # 346/582  微结构买卖/高低价
    "mmp_nlp_sentiment",          # 319/1629 正负情绪
    "analyst_revision_horizons",  # 297/1095 上下修
    "analyst4",                   # 277/1105 最高最低预期
    "pattern_scores",             # 221/504  上下突破形态
    "option_horizon_decomp",      # 219/501  call/put 波动
    "continuation_score",         # 197/560  bull/bear 相似度
    "option_chart_model",         # 188/439  call/put 权利金
    "other580",                   # 158/403  正负变化
    "pv98",                       # 148/352  区间最高最低
    "predictive_starmine",        # 114/1196 上调下调计数
    "finnews_nlp_scores",         #  87/105  正负新闻分
    "ai_news_scores",             #  85/105
    "nlp_news_scores",            #  72/84
)

SUPPORT = {"currency", "country", "exchange", "sector", "industry", "subindustry",
           "market", "cap", "assets", "returns", "close", "volume", "open", "high",
           "low", "vwap", "adv20", "sharesout", "split", "dividend"}

# 配对类型。策略型（多空/买卖/上下修）经济含义最清楚，边界型（最高/最低）次之。
# 名字里同时含多个反义对时，按这里的顺序取第一个命中的。
PAIR_KIND = (
    ("direction", (("bull", "bear"), ("buy", "sell"), ("call", "put"),
                   ("positive", "negative"), ("actual", "estimate"), ("bid", "ask"),
                   ("gross", "net"), ("inflow", "outflow"), ("upgrade", "downgrade"),
                   ("increase", "decrease"), ("long", "short"), ("gain", "loss"),
                   ("best", "worst"), ("strong", "weak"), ("import", "export"),
                   ("supply", "demand"))),
    ("bounds", (("high", "low"), ("max", "min"), ("begin", "end"), ("start", "end"),
                ("first", "last"), ("upper", "lower"), ("top", "bottom"),
                ("over", "under"), ("above", "below"), ("entry", "exit"))),
)


def pair_kind(field, peer):
    """判断这一对属于哪种经济关系：direction（多空/买卖）还是 bounds（最高最低）。"""
    lf, lp = (field or "").lower(), (peer or "").lower()
    for kind, pairs in PAIR_KIND:
        for a, b in pairs:
            for x, y in ((a, b), (b, a)):
                if x in lf and y in lp:
                    return kind
    return "other"


def alpha_tier(alphas):
    """字段热度分档。实测甜点区是 alphas 1~20（L4：新上架 × alphaCount 1~20）；
    alphas=0 的 9 个数据集 380 条模拟最高只有 0.99（P26）⇒ 不能当首选。"""
    if alphas is None:
        return 3
    if 1 <= alphas <= 50:
        return 0        # 甜点区：被验证过有信号，但还没被挖穿
    if 51 <= alphas <= 200:
        return 1        # 热门但未饱和
    if alphas > 200:
        return 2        # 高度拥挤，PC 风险
    return 4            # alphas = 0：多数是死字段


def load_done():
    """已测过的 (dataset, field)：sweet + ra 的 closed，加上撞车地图判死的。"""
    done = set()
    for run in ("smart_usa_d1_sweet", "smart_usa_d1_ra", "smart_usa_d1_smart"):
        sp = ROOT / "30_runs" / run / "state.json"
        if not sp.exists():
            continue
        d = json.loads(sp.read_text(encoding="utf-8"))
        for v in (d.get("closed") or {}).values():
            if v.get("dataset") and v.get("field"):
                done.add((v["dataset"], v["field"]))
    idx = ROOT / "foundation" / "traversed_index.tsv"
    if idx.exists():
        with idx.open(encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                try:
                    if float(r.get("best_sharpe") or 0) < 0.5:
                        done.add((r["dataset"], r["field"]))
                except (TypeError, ValueError):
                    continue
    return done


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="USA")
    ap.add_argument("--limit", type=int, default=300, help="最多产出多少个字段")
    ap.add_argument("--datasets", default=None, help="逗号分隔；默认用 PAIR_RICH")
    ap.add_argument("--max-alpha", type=int, default=200, help="字段 alphaCount 上限")
    ap.add_argument("--min-cov", type=float, default=0.9)
    ap.add_argument("--emit", default=None, help="写到这个路径（JSON）")
    ap.add_argument("--dry-run", action="store_true", help="只打印筛选结果")
    a = ap.parse_args()

    names = ([d.strip() for d in a.datasets.split(",") if d.strip()]
             if a.datasets else list(PAIR_RICH))
    con = sqlite3.connect(DB)
    ph = ",".join("?" * len(names))
    rows = con.execute(
        f"SELECT ds, field, type, cov, alphas, users, cat FROM fields "
        f"WHERE region=? AND type='MATRIX' AND ds IN ({ph})", (a.region, *names)).fetchall()
    con.close()

    by_ds = defaultdict(list)
    for ds, f, t, cov, al, us, cat in rows:
        by_ds[ds].append({"dataset": ds, "field": f, "type": t, "cov": cov,
                          "alphas": al or 0, "users": us or 0, "category": cat})

    done = load_done()
    black = set()
    bl = ROOT / "foundation" / "blacklist.txt"
    if bl.exists():
        black = {l.strip() for l in bl.read_text(encoding="utf-8").splitlines()
                 if l.strip() and not l.startswith("#")}

    picked, seen_peer = [], set()
    for ds in names:
        pool = by_ds.get(ds) or []
        cands = []
        for item in pool:
            f = item["field"]
            if (ds, f) in done or f in black or f in SUPPORT:
                continue
            if (item.get("cov") or 0) < a.min_cov:
                continue
            if item["alphas"] > a.max_alpha:
                continue
            peer = P.pair_peer(f, pool)
            if not peer:
                continue
            pkey = tuple(sorted((f, peer["field"])))
            if pkey in seen_peer:            # 一对只取一次
                continue
            seen_peer.add(pkey)
            kind = pair_kind(f, peer["field"])
            cands.append({**item, "pair": peer["field"], "pair_kind": kind})
        # 排序：甜点区优先 → 策略型配对优先 → 覆盖率 → 热度
        cands.sort(key=lambda x: (alpha_tier(x["alphas"]),
                                  0 if x["pair_kind"] == "direction" else 1,
                                  -(x.get("cov") or 0),
                                  x["alphas"], x["field"]))
        picked.extend(cands)

    picked = picked[:a.limit]
    by_ds_cnt = defaultdict(int)
    kinds = defaultdict(int)
    tiers = defaultdict(int)
    for x in picked:
        by_ds_cnt[x["dataset"]] += 1
        kinds[x["pair_kind"]] += 1
        tiers[alpha_tier(x["alphas"])] += 1

    print(f"候选 {len(picked)} 个字段（每对只取一次），涉及 {len(by_ds_cnt)} 个数据集")
    for ds, n in sorted(by_ds_cnt.items(), key=lambda kv: -kv[1]):
        print(f"   {ds:28s} {n:4d}")
    print(f"\n配对类型: {dict(kinds)}")
    tier_name = {0: "甜点区 1-50", 1: "热门 51-200", 2: "拥挤 >200", 4: "alphas=0（多为死字段）"}
    print("热度分布: " + " · ".join(f"{tier_name[k]} {v}" for k, v in sorted(tiers.items())))
    print()
    print("前 15 个：")
    for x in picked[:15]:
        print(f"   {x['dataset']:22s} {x['field'][:40]:40s} <-> {x['pair'][:26]:26s} "
              f"{x['pair_kind']:9s} a={x['alphas']:4d} cov={x['cov']:.2f}")

    payload = [{k: x[k] for k in ("dataset", "field", "type", "alphas", "users", "cov", "category")}
               for x in picked]
    if a.emit:
        out = ROOT / a.emit if not Path(a.emit).is_absolute() else Path(a.emit)
        out.write_text(json.dumps({"op": "add_fields", "source": "pair_plan",
                                   "fields": payload}, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        print(f"\n写出 {out}")
    if a.dry_run:
        print("\n(dry-run，未写文件)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
