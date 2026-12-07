# -*- coding: utf-8 -*-
"""读一个 multi-sim 的每个 child alpha 指标（只读，不占槽）。

为什么需要
    multi-sim 的 `/simulations/{sim}` 只给父状态，真正的 Sharpe/Fit 在各 child 上。
    而且 `pending.jsonl` 只记了 tag 顺序，child 顺序与 tag 顺序一致但需要人工核对，
    所以这里按顺序对齐并把 tag 打出来。

用法
    ./py.cmd tools/sim_children.py 1SSR6xcCP52n93KPpZqV8oy ra_tune_047
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def main(argv: list[str]) -> int:
    sim = argv[0]
    tag = argv[1] if len(argv) > 1 else ""
    c = BrainClient()
    c.login()

    # `/simulations/{sim}` 返回 {"children": [子 sim id...], "status": ...}；
    # 没有 `/children` 这个端点（404）。子 sim 才有 `alpha` 字段。
    parent = c.get(f"{API}/simulations/{sim}").json()
    kids = parent.get("children") or []
    print(f"父状态 {parent.get('status')}")

    tags: list[str] = []
    if tag:
        p = ROOT / "30_runs" / tag / "pending.jsonl"
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    tags.extend(json.loads(line).get("tags") or [])

    print(f"sim={sim} children={len(kids)}")
    rows = []
    for i, sid in enumerate(kids):
        nm = tags[i] if i < len(tags) else f"#{i}"
        ks = c.get(f"{API}/simulations/{sid}").json()
        aid = ks.get("alpha") or ""
        if not aid:
            print(f"{nm:14s} 无 alpha（状态 {ks.get('status')}）")
            continue
        a = c.get(f"{API}/alphas/{aid}").json()
        is_ = a.get("is") or {}
        st = a.get("settings") or {}
        ch = {x.get("name"): x for x in (is_.get("checks") or [])}
        su = ch.get("LOW_SUB_UNIVERSE_SHARPE") or {}
        ratio = (su.get("value") / su.get("limit")) if su.get("value") and su.get("limit") else 0.0
        fails = [x["name"] for x in (is_.get("checks") or []) if x.get("result") == "FAIL"]
        row = {
            "tag": nm, "alpha": aid,
            "sh": is_.get("sharpe"), "fit": is_.get("fitness"),
            "tvr": is_.get("turnover"), "ret": is_.get("returns"),
            "margin_bp": round((is_.get("margin") or 0) * 10000, 2),
            "sub": su.get("value"), "sub_lim": su.get("limit"),
            "sub_ratio": round(ratio, 3),
            "fails": fails,
            "region": st.get("region"), "uni": st.get("universe"),
        }
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False))

    out = ROOT / "30_runs" / tag / "read.json"
    if tag and rows:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n已写 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
