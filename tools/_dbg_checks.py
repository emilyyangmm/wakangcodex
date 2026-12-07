# -*- coding: utf-8 -*-
"""打印若干 alpha 的全部检查项（只读 GET /alphas/{id}，不触发 /check 重置）。"""
import sys, json
sys.path.insert(0, "lib")
from brain_client import BrainClient

c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    d = c.get(f"https://api.worldquantbrain.com/alphas/{aid}").json()
    is_ = d.get("is") or {}
    print("=" * 70)
    print(aid, "sh", is_.get("sharpe"), "fit", is_.get("fitness"),
          "tvr", is_.get("turnover"), "ret", is_.get("returns"),
          "dd", is_.get("drawdown"), "margin", is_.get("margin"))
    for x in (is_.get("checks") or []):
        if x.get("result") != "PASS":
            print(f"  {x.get('result'):8s} {x.get('name'):28s} val={x.get('value')} lim={x.get('limit')}")
    print("  全部:", len(is_.get("checks") or []))
