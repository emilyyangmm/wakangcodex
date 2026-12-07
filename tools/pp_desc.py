# -*- coding: utf-8 -*-
"""给 PPAC 候选补 Power Pool 描述（≥100 字符），再看相关检查是否转 PASS。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"

DESC = (
    "Hypothesis: retail attention is not priced continuously. When a stock's 14-day Google search "
    "interest rises relative to its own 28-day baseline, the spike reflects new retail attention that "
    "has not yet been fully expressed in price, so the subsequent order flow pushes the price further "
    "over the following days before it mean-reverts. Data: both fields come from stock_search_trends "
    "only, a 2026 dataset of ticker-level Google Trends search interest; taking the ratio removes each "
    "stock's permanent attention level so the signal measures an attention surprise rather than "
    "attention itself. Operators: one division forms the surprise, and group_rank within subindustry "
    "converts it into a cross-sectional rank so that spikes are compared against peers with a similar "
    "business model. The alpha uses two data fields and three operators and is therefore a single "
    "dataset (ATOM) alpha."
)


def main(argv=None) -> int:
    aids = argv or sys.argv[1:] or ["9qlAxLEo"]
    c = BrainClient(); c.login()
    for aid in aids:
        before = c.get(f"{API}/alphas/{aid}").json()
        old = (before.get("regular") or {}).get("description")
        w = c._request("PATCH", f"{API}/alphas/{aid}",
                       json={"regular": {"description": DESC}})
        print(f"{aid}  PATCH {w.status_code}  原描述长度={len(old or '')} 新={len(DESC)}")
        time.sleep(3)
        d = c.get(f"{API}/alphas/{aid}").json()
        now = (d.get("regular") or {}).get("description") or ""
        print(f"   回读长度 {len(now)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
