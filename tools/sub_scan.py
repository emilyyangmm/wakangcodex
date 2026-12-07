# -*- coding: utf-8 -*-
"""按子宇宙绝对值排序看已跑完的批次。

子宇宙硬门槛是绝对值 0.84（不是比例），所以直接看 sub 值比看 ratio 直观。
用法：
    python tools/sub_scan.py vec01 --min-sh 1.2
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
    ap.add_argument("--min-sh", type=float, default=1.2)
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--chunk", type=int, default=4)
    a = ap.parse_args(argv)

    b = json.loads((ROOT / "20_batches" / f"{a.tag}.json").read_text(encoding="utf-8"))
    cases = b["cases"]
    ev = [json.loads(l) for l in (ROOT / "30_runs" / "_events.jsonl")
          .read_text(encoding="utf-8").splitlines() if f'"{a.tag}"' in l]

    c = BrainClient()
    c.login()

    rows = []
    for e in ev:
        ci = e["chunk"]
        r = c._request("GET", f"{API}/simulations/{e['sim']}")
        if r.status_code != 200:
            continue
        for k, sid in enumerate(r.json().get("children") or []):
            rr = c._request("GET", f"{API}/simulations/{sid}")
            if rr.status_code != 200:
                continue
            aid = rr.json().get("alpha")
            if not aid:
                continue
            idx = ci * a.chunk + k
            if idx >= len(cases):
                continue
            m = c._request("GET", f"{API}/alphas/{aid}").json().get("is", {}) or {}
            chk = {x.get("name"): x.get("value") for x in (m.get("checks") or [])}
            rows.append({
                "alpha": aid,
                "sharpe": m.get("sharpe") or 0,
                "fitness": m.get("fitness") or 0,
                "turnover": m.get("turnover") or 0,
                "sub": chk.get("LOW_SUB_UNIVERSE_SHARPE") or 0,
                "tag": cases[idx]["tag"],
                "note": cases[idx].get("note", ""),
            })

    pool = [r for r in rows if r["sharpe"] >= a.min_sh]
    print(f"{a.tag}: {len(rows)} 条已出，其中 Sharpe>={a.min_sh} 的 {len(pool)} 条\n")
    print(f"{'alpha':10s} {'Sh':>5s} {'Fit':>5s} {'TVR':>7s} {'sub':>5s}  tag")
    for r in sorted(pool, key=lambda x: (-x["sub"], -x["sharpe"]))[: a.top]:
        flag = " <<<" if (r["sub"] >= 0.84 and r["sharpe"] >= 1.58) else ""
        print(f"{r['alpha']:10s} {r['sharpe']:5.2f} {r['fitness']:5.2f} "
              f"{r['turnover']*100:6.1f}% {r['sub']:5.2f}  {r['tag'][:46]}{flag}")

    good = [r for r in rows if r["sub"] >= 0.84 and r["sharpe"] >= 1.58]
    print(f"\n子宇宙与 Sharpe 双过线的：{len(good)} 条")
    for r in good:
        print(f"  {r['alpha']}  sh={r['sharpe']:.2f} fit={r['fitness']:.2f} "
              f"tvr={r['turnover']*100:.1f}% sub={r['sub']:.2f}  {r['tag']}")


if __name__ == "__main__":
    main()
