# -*- coding: utf-8 -*-
"""只读：打印指定 alpha 的指定检查项 value/limit/result。"""
import sys, json
sys.path.insert(0, "lib")
from brain_client import BrainClient

WANT = {"DATA_DIVERSITY", "LOW_SUB_UNIVERSE_SHARPE", "REGULAR_SUBMISSION",
        "MATCHES_THEMES", "PROD_CORRELATION", "SELF_CORRELATION", "UNIVERSE_SIZE"}

c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    d = c.get(f"https://api.worldquantbrain.com/alphas/{aid}").json()
    is_ = d.get("is") or {}
    print("=" * 72)
    print(aid, "type=", d.get("type"), "sh", is_.get("sharpe"), "fit", is_.get("fitness"))
    for x in (is_.get("checks") or []):
        n = x.get("name")
        if n in WANT:
            print(f"  {str(x.get('result')):8s} {n:24s} val={x.get('value')} lim={x.get('limit')}")
    print("  设置:", d.get("settings", {}).get("instrumentType"), d.get("settings", {}).get("region"),
          d.get("settings", {}).get("universe"), d.get("settings", {}).get("delay"))
