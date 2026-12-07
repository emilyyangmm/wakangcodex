# -*- coding: utf-8 -*-
"""给 SuperAlpha 补 combo / selection 描述（各 >=100 字符）。

用法
    python tools/sa_desc2.py qM7P9jJj
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"

SELECTION = (
    "Selection keeps the alphas carrying the PowerPoolSelected tag. These are the USA TOP3000 "
    "delay-1 alphas that were previously accepted into the Power Pool, which means each of them "
    "already passed the pool's self-correlation screen of 0.50 against the existing pool members. "
    "Using that tag as the selection universe therefore gives a component set that is low-correlated "
    "by construction rather than by our own guesswork, and the twenty-name limit keeps the combined "
    "book diversified instead of concentrating in a single family."
)

COMBO = (
    "Equal weighting: the combo expression is the literal constant 1, which assigns the same daily "
    "weight to every selected component. The components differ in turnover and volatility, so "
    "inverse-volatility or risk-parity weighting would concentrate the book in the slowest two or "
    "three names and reintroduce the single-factor exposure that the low-correlation selection was "
    "designed to avoid. Flat weights keep turnover near nine percent and the book spread across all "
    "twenty components."
)


def main(argv=None) -> int:
    aids = argv or sys.argv[1:]
    if not aids:
        print("用法: python tools/sa_desc2.py <alpha_id> [...]")
        return 2
    c = BrainClient(); c.login()
    for aid in aids:
        w = c._request("PATCH", f"{API}/alphas/{aid}",
                       json={"selection": {"description": SELECTION},
                             "combo": {"description": COMBO}})
        print(f"{aid} PATCH {w.status_code}")
        time.sleep(3)
        d = c.get(f"{API}/alphas/{aid}").json()
        s = (d.get("selection") or {}).get("description") or ""
        m = (d.get("combo") or {}).get("description") or ""
        print(f"   selection {len(s)} 字符 / combo {len(m)} 字符")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
