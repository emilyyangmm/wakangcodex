# -*- coding: utf-8 -*-
"""Osmosis 组合审计：每个 scope 里到底放了哪些 alpha、谁在拖后腿。

为什么需要它
    Osmosis Multiplier（1~2）不是按"你交了多少条"算的，而是按**你分配进各 scope 的
    那批 alpha 的实际表现**每天重算。所以：
        · 配置一周才锁一次，但乘数天天变；
        · 乘数低 ≠ 配置没满，而是**选进去的条质量不够/彼此太像**。
    这个脚本把每个 scope 的成员逐条列出来，标出最该被替换的那几条。

用法
    python tools/osmosis_audit.py
    python tools/osmosis_audit.py --min-points 1
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-points", type=int, default=1, help="只统计分配了点数(>该值)的 alpha")
    ap.add_argument("--limit", type=int, default=400)
    a = ap.parse_args(argv)

    c = BrainClient(); c.login()

    # 先把 scope 配置读出来（哪些 scope 有分配）
    r = c.get(f"{API}/users/self/consultant/summary")
    summ = r.json() if r.status_code == 200 else {}
    scopes = {(s["region"], s["delay"]): s for s in summ.get("osmosis", [])}
    active_scopes = {k: v for k, v in scopes.items() if (v.get("pointsAllocated") or 0) > 0}
    print(f"已分配点数的 scope：{len(active_scopes)} 个")
    for (reg, dl), s in sorted(active_scopes.items()):
        flag = "✅" if (s.get("alphas") or 0) >= 10 and (s.get("pointsAllocated") or 0) >= 100000 else "⚠️"
        print(f"  {flag} {reg}/D{dl}: {s.get('alphas')} 条 / {s.get('pointsAllocated'):,} 点"
              f"  scalable={s.get('scalable')}")

    # 拉 ACTIVE alpha，按 osmosisPoints 归组
    rows, off = [], 0
    while len(rows) < a.limit:
        r = c.get(f"{API}/users/self/alphas",
                  params={"limit": 50, "offset": off, "status": "ACTIVE"})
        if r.status_code != 200:
            break
        page = r.json().get("results", [])
        if not page:
            break
        rows += page
        off += 50
        if len(page) < 50:
            break
    print(f"\nACTIVE 共取到 {len(rows)} 条")

    groups = defaultdict(list)
    pool = defaultdict(list)          # 同 scope 内全部 ACTIVE（含未分配），用于找备胎
    for x in rows:
        pts = x.get("osmosisPoints") or 0
        st = x.get("settings") or {}
        key = (st.get("region"), st.get("delay"))
        rec = {
            "aid": x.get("id"), "points": pts,
            "sharpe": (x.get("is") or {}).get("sharpe"),
            "fitness": (x.get("is") or {}).get("fitness"),
            "turnover": (x.get("is") or {}).get("turnover"),
            "margin_bp": round(((x.get("is") or {}).get("margin") or 0) * 10000, 2),
            "grade": x.get("grade"),
            "code": ((x.get("regular") or {}).get("code") or "")[:56],
        }
        pool[key].append(rec)
        if pts >= a.min_points:
            groups[key].append(rec)

    if not groups:
        print("⚠️ 没有取到带 osmosisPoints 的 alpha（列表接口可能不返回该字段）")
        return 1

    for key in sorted(groups, key=lambda k: -(sum(x["points"] for x in groups[k]))):
        g = sorted(groups[key], key=lambda x: (x["fitness"] or 0))
        n = len(g)
        pts = sum(x["points"] for x in g)
        avg_fit = sum((x["fitness"] or 0) for x in g) / n
        avg_tvr = sum((x["turnover"] or 0) for x in g) / n
        print(f"\n=== {key[0]}/D{key[1]}  {n} 条 / {pts:,} 点  "
              f"平均 fitness {avg_fit:.2f}  平均换手 {avg_tvr:.1%} ===")
        print(f"  {'alpha':<10}{'pts':>8}{'sh':>6}{'fit':>6}{'tvr':>7}{'mg':>7}  最该替换的排前面")
        for x in g:
            mark = "🔴" if (x["fitness"] or 0) < 0.8 else ("⚠️" if (x["fitness"] or 0) < 1.0 else "  ")
            print(f"  {x['aid']:<10}{x['points']:>8,}{x['sharpe'] or 0:>6.2f}{x['fitness'] or 0:>6.2f}"
                  f"{x['turnover'] or 0:>7.1%}{x['margin_bp']:>7.1f}  {mark} {x['code']}")

        # —— 备胎：同 scope 内未分配、fitness 高于本 scope 最差的几条
        worst = min((x["fitness"] or 0) for x in g)
        alt = sorted([x for x in pool[key] if x["points"] < a.min_points],
                     key=lambda x: -(x["fitness"] or 0))[:5]
        if alt:
            print(f"  ── 可换进来的同 scope 备胎（未分配，按 fitness 降序，本 scope 最差 {worst:.2f}）")
            for x in alt:
                better = "✅" if (x["fitness"] or 0) > worst else "  "
                print(f"  {x['aid']:<10}{'—':>8}{x['sharpe'] or 0:>6.2f}{x['fitness'] or 0:>6.2f}"
                      f"{x['turnover'] or 0:>7.1%}{x['margin_bp']:>7.1f}  {better} {x['code']}")
        else:
            print("  ── 该 scope 没有未分配的备胎（要换只能先去产新 alpha）")

    print("\n口径：乘数按成员的实际表现每天重算；配置每周日 23:59 EST 才锁。"
          "低 fitness / 高换手 / 同族重复 = 拖后腿。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
