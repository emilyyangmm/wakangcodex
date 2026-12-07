# -*- coding: utf-8 -*-
"""只读：拉 ARC 父 alpha 的全部 child 指标，判断能不能凑够 2 个可提交。"""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

def num(x):
    try: return float(x)
    except (TypeError, ValueError): return None

for aid in ("np6wabQd", "QPWm0OdK"):
    r = c._request("GET", "%s/alphas/%s/alphas" % (API, aid))
    kids = (r.json() or {}).get("results") or []
    print("="*20, aid, "children:", len(kids))
    for k in kids:
        d = c.get_alpha_details(k["id"])
        isd = d.get("is") or {}
        reg = (d.get("settings") or {}).get("region")
        checks = isd.get("checks") or []
        fails = [x.get("name") for x in checks if x.get("result") == "FAIL"]
        print("  %-10s %-5s sh=%-6s fit=%-6s tvr=%-7s margin=%-8s FAIL=%s" % (
            k["id"], reg, isd.get("sharpe"), isd.get("fitness"),
            ("%.4f" % num(isd.get("turnover"))) if num(isd.get("turnover")) is not None else "-",
            ("%.1fbp" % (num(isd.get("margin"))*10000)) if num(isd.get("margin")) is not None else "-",
            ",".join(fails) or "-"))
