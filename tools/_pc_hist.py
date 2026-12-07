# -*- coding: utf-8 -*-
"""查 RA 系 alpha 的 PC 历史记录：有没有算过、结果多少。"""
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
ids = ["omal2zW5", "9qlro6WK", "e7a0A2Q6", "1YWdvmGR", "3q0RdQbz",
       "npa20xpz", "vRAl0wRr", "A1xP6j1E"]
for aid in ids:
    a = c._request("GET", f"{API}/alphas/{aid}").json()
    isd = a.get("is") or {}
    pc = next((x for x in (isd.get("checks") or []) if x.get("name") == "PROD_CORRELATION"), None)
    sc = next((x for x in (isd.get("checks") or []) if x.get("name") == "SELF_CORRELATION"), None)
    print(f"{aid} type={a.get('type')}: "
          f"PC={pc.get('result') if pc else 'none'}({pc.get('value') if pc else ''}) "
          f"SC={sc.get('result') if sc else 'none'}({sc.get('value') if sc else ''})")
