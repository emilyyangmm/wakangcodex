# -*- coding: utf-8 -*-
"""给 SuperAlpha 补 combo / selection 描述（平台要求各 >=100 字符）。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"

AID = "rK7QzRRj"

SELECTION = (
    "Selection keeps the ten USA TOP3000 delay-1 alphas carrying the agent research tag, which "
    "were produced by the automated agent workflow and are mutually low-correlated. This set was "
    "chosen deliberately because it is disjoint from the SA1021 and SAIND1023 pools already used by "
    "the existing SuperAlphas, so the combination draws on signals that are not already represented "
    "in those books rather than re-weighting the same components."
)

COMBO = (
    "Equal weighting: the combo expression is the literal constant 1, which assigns the same daily "
    "weight to every selected component. The components differ widely in turnover (13 to 34 percent) "
    "and volatility, so inverse-volatility or risk-parity schemes would concentrate the book in the "
    "slowest names and reintroduce single-factor exposure. Flat weights keep turnover near 23 percent, "
    "inside the intended band, and keep the book diversified."
)


def main() -> int:
    c = BrainClient(); c.login()
    body = {"selection": {"description": SELECTION}, "combo": {"description": COMBO}}
    w = c._request("PATCH", f"{API}/alphas/{AID}", json=body)
    print("PATCH", w.status_code, w.text[:200])
    time.sleep(5)
    d = c.get(f"{API}/alphas/{AID}").json()
    sel = (d.get("selection") or {}).get("description") or ""
    com = (d.get("combo") or {}).get("description") or ""
    print(f"selection desc {len(sel)} 字符 | combo desc {len(com)} 字符")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
