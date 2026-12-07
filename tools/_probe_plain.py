# -*- coding: utf-8 -*-
"""只读：读 alpha 详情里的 checks（不触发 /check，不占节流桶）。"""
import json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    d = c.get_alpha_details(aid)
    isd = d.get("is") or {}
    print("="*80); print(aid, "| status:", d.get("status"))
    print("  sh=%s fit=%s tvr=%s margin=%s dd=%s" % (isd.get("sharpe"), isd.get("fitness"),
          isd.get("turnover"), isd.get("margin"), isd.get("drawdown")))
    for ck in isd.get("checks") or []:
        print("   [%-7s] %-40s %-10s | %-8s" % (ck.get("result"), ck.get("name"),
              ck.get("value"), ck.get("limit")))
    time.sleep(1)
