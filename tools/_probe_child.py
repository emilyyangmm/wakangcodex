# -*- coding: utf-8 -*-
"""只读：拉 ARC 父的 children 及其指标。"""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    print("="*78); print("parent", aid)
    r = c._request("GET", "%s/alphas/%s/alphas" % (API, aid))
    if r.status_code != 200:
        print("  http", r.status_code, (r.text or "")[:120]); continue
    j = r.json()
    kids = j if isinstance(j, list) else (j.get("alphas") or j.get("results") or [])
    print("  children:", len(kids))
    for k in kids:
        isd = k.get("is") or {}
        s = k.get("settings") or {}
        fails = [x.get("name") for x in (isd.get("checks") or []) if x.get("result") == "FAIL"]
        print("   %-10s %-6s %-10s sh=%-5s fit=%-5s tvr=%-7s mg=%-8s FAIL=%s" % (
            k.get("id"), s.get("region"), s.get("universe"), isd.get("sharpe"),
            isd.get("fitness"), isd.get("turnover"), isd.get("margin"), fails))
