# -*- coding: utf-8 -*-
"""从账户里**已通过审核**的 ACTIVE alpha 反查：什么样的信号能让 IS_LADDER 过 1.58。

逻辑
    能成为 ACTIVE 的 alpha，说明它当初提交时 REGULAR 全套检查都过了。
    所以这批 alpha 的 `IS_LADDER_SHARPE` 一定 ≥1.58 —— 它们是"ladder 能过"的实证样本。
    按 category / dataset 聚合，就能看出哪类信号的年度稳定性天然够。

输出
    30_runs/_active_scan.json  全量明细（可反复分析）
    终端打印按 category 与 dataset 的 ladder 分布

用法
    python tools/mine_active.py --limit 60
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=60, help="最多扫多少条 ACTIVE")
    ap.add_argument("--sleep", type=float, default=0.35)
    a = ap.parse_args(argv)

    c = BrainClient(); c.login()
    ids = []
    off = 0
    while len(ids) < a.limit:
        r = c.get("https://api.worldquantbrain.com/users/self/alphas",
                  params={"limit": 50, "offset": off, "status": "ACTIVE"})
        if r.status_code != 200:
            print(f"列表 {r.status_code}: {r.text[:120]}")
            break
        page = r.json().get("results", [])
        if not page:
            break
        ids += [x["id"] for x in page]
        off += 50
        if len(page) < 50:
            break
    ids = ids[: a.limit]
    print(f"取到 {len(ids)} 条 ACTIVE，开始逐条读取 ...")

    rows = []
    for i, aid in enumerate(ids, 1):
        try:
            d = c.get_alpha_details(aid)
        except Exception as e:
            print(f"  {aid} 失败 {type(e).__name__}")
            continue
        is_ = d.get("is") or {}
        st = d.get("settings") or {}
        checks = {x.get("name"): x for x in (is_.get("checks") or [])}
        lad = (checks.get("IS_LADDER_SHARPE") or {}).get("value")
        cls = d.get("classifications")
        cat = d.get("category")
        if not cat:
            if isinstance(cls, list):
                cat = (cls[0] if cls and isinstance(cls[0], str)
                       else next((x.get("name") for x in cls if isinstance(x, dict) and x.get("name")), None))
            elif isinstance(cls, dict):
                cat = cls.get("category")
        rows.append({
            "alpha_id": aid,
            "category": cat,
            "region": st.get("region"), "delay": st.get("delay"),
            "universe": st.get("universe"), "decay": st.get("decay"),
            "neutralization": st.get("neutralization"),
            "sharpe": is_.get("sharpe"), "fitness": is_.get("fitness"),
            "turnover": is_.get("turnover"),
            "margin_bp": round((is_.get("margin") or 0) * 10000, 2),
            "ladder": lad,
            "sets": [p.get("id") for p in (d.get("pyramids") or [])][:4],
            "code": (d.get("regular") or {}).get("code") or "",
        })
        if i % 10 == 0:
            print(f"  {i}/{len(ids)} ...")
        time.sleep(a.sleep)

    out = ROOT / "30_runs" / "_active_scan.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n明细已写 {out}（{len(rows)} 条）")

    # ── 按 region/category 汇总 ──────────────────────────────────
    def agg(key):
        g = defaultdict(list)
        for r in rows:
            g[r[key] or "?"].append(r)
        print(f"\n{'':<22}{'n':>4}{'ladder中位':>11}{'ladder最高':>11}{'sharpe中位':>11}{'tvr中位':>9}")
        for k, v in sorted(g.items(), key=lambda kv: -len(kv[1])):
            lads = sorted(x["ladder"] for x in v if x["ladder"] is not None)
            shs = sorted(x["sharpe"] for x in v if x["sharpe"] is not None)
            tvs = sorted(x["turnover"] for x in v if x["turnover"] is not None)
            med = lambda xs: xs[len(xs) // 2] if xs else 0
            print(f"{k:<22}{len(v):>4}{med(lads):>11.2f}{(max(lads) if lads else 0):>11.2f}"
                  f"{med(shs):>11.2f}{med(tvs):>9.4f}")

    print("\n=== 按 region ===")
    agg("region")
    print("\n=== 按 category（金字塔类别）===")
    agg("category")
    print("\n=== 按中性化 ===")
    agg("neutralization")

    # ── 最值钱的：ladder 高 且 换手 15~30%（能进主题）──
    print("\n=== ladder ≥1.58 且 换手 15%~30% 的历史样本 ===")
    hot = [r for r in rows if (r["ladder"] or 0) >= 1.58
           and 0.15 <= (r["turnover"] or 0) <= 0.30]
    print(f"命中 {len(hot)} 条：")
    for r in sorted(hot, key=lambda x: -(x["sharpe"] or 0))[:12]:
        print(f"  {r['alpha_id']:<10}{r['region']:<5}D{r['delay']} {str(r['category']):<14}"
              f"sh {r['sharpe']:.2f} fit {r['fitness']:.2f} tvr {r['turnover']:.3f} "
              f"ladder {r['ladder']:.2f}  {r['code'][:58]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
