# -*- coding: utf-8 -*-
"""跑批中途读结果（不等 collect）。

run_pool 的 results.json 只在 collect 时写；跑到一半想看排名就用这个。
按 _events.jsonl 里的 sim trail 逐 chunk 拉 children，再按 chunk 顺序对齐批次 cases。

用法：
    python tools/live_screen.py bulk02 --top 15
    python tools/live_screen.py bulk02 --top 15 --relax
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--relax", action="store_true")
    ap.add_argument("--chunk", type=int, default=4)
    a = ap.parse_args(argv)

    b = json.loads((ROOT / "20_batches" / f"{a.tag}.json").read_text(encoding="utf-8"))
    cases = b["cases"]
    ev = [json.loads(l) for l in (ROOT / "30_runs" / "_events.jsonl")
          .read_text(encoding="utf-8").splitlines() if f'"{a.tag}"' in l]
    if not ev:
        print("没有事件记录")
        return

    c = BrainClient()
    c.login()

    lo, hi = (0.10, 0.70) if a.relax else (0.15, 0.30)
    rows = []
    for e in ev:
        ci = e["chunk"]
        r = c._request("GET", f"{API}/simulations/{e['sim']}")
        if r.status_code != 200:
            continue
        j = r.json()
        kids = j.get("children") or []
        if not kids:
            continue
        for k, sid in enumerate(kids):
            rr = c._request("GET", f"{API}/simulations/{sid}")
            if rr.status_code != 200:
                continue
            jj = rr.json()
            aid = jj.get("alpha")
            if not aid:
                continue
            idx = ci * a.chunk + k
            if idx >= len(cases):
                continue
            m = c._request("GET", f"{API}/alphas/{aid}").json().get("is", {}) or {}
            chk = {x.get("name"): x.get("value") for x in (m.get("checks") or [])}
            sub = chk.get("LOW_SUB_UNIVERSE_SHARPE")
            sh = m.get("sharpe") or 0
            rows.append({
                "alpha": aid,
                "sharpe": sh,
                "fitness": m.get("fitness") or 0,
                "turnover": m.get("turnover") or 0,
                "margin": m.get("margin") or 0,
                "sub": sub,
                "sub_ratio": (sub / sh) if (sub and sh) else 0,
                "tag": cases[idx]["tag"],
                "expr": cases[idx]["expr"],
            })

    done = len(rows)
    # 子宇宙比值 0.432 是硬门槛（QUICK 模式也给这个数，不用等 FULL）
    ok = [r for r in rows if r["sharpe"] >= 1.58 and r["fitness"] >= 1.0
          and lo <= r["turnover"] <= hi and r["sub_ratio"] >= 0.432]
    near = [r for r in rows if r["sharpe"] >= 1.58 and r["fitness"] >= 1.0
            and lo <= r["turnover"] <= hi and r["sub_ratio"] < 0.432]
    print(f"{a.tag}: 已出结果 {done} / 计划 {len(cases)}；"
          f"四项全过（Sh/Fit/TVR/子宇宙比>=0.432）{len(ok)} 条；"
          f"仅子宇宙挂 {len(near)} 条\n")
    if ok:
        print(f"{'alpha':10s} {'Sh':>5s} {'Fit':>5s} {'TVR':>7s} {'sub比':>6s}  表达式")
        for r in sorted(ok, key=lambda x: -x["fitness"])[: a.top]:
            print(f"{r['alpha']:10s} {r['sharpe']:5.2f} {r['fitness']:5.2f} "
                  f"{r['turnover']*100:6.1f}% {r['sub_ratio']:6.2f}  {r['expr'][:84]}")
    if near:
        print(f"\n-- 其余指标都过、只差子宇宙的 {min(len(near),5)} 条 --")
        for r in sorted(near, key=lambda x: -x["sub_ratio"])[:5]:
            print(f"{r['alpha']:10s} sh={r['sharpe']:5.2f} fit={r['fitness']:5.2f} "
                  f"tvr={r['turnover']*100:5.1f}% sub={r['sub_ratio']:.2f}")

    print(f"\n--- 按 Sharpe 前 {a.top}（不限换手/子宇宙）---")
    for r in sorted(rows, key=lambda x: -x["sharpe"])[: a.top]:
        print(f"{r['alpha']:10s} sh={r['sharpe']:5.2f} fit={r['fitness']:5.2f} "
              f"tvr={r['turnover']*100:6.1f}%  {r['expr'][:88]}")


if __name__ == "__main__":
    main()
