# -*- coding: utf-8 -*-
"""只读：批量读 PC（/alphas/{id}/correlations/prod 顶层 max）。R13：不必跑 /check。"""
import json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
ids = sys.argv[1:] or ["XgNlNjbx", "QPW1NVVM"]
for aid in ids:
    r = c._request("GET", "%s/alphas/%s/correlations/prod" % (API, aid))
    txt = (r.text or "")[:200]
    if r.status_code != 200:
        print("%-10s http=%s %s" % (aid, r.status_code, txt)); time.sleep(2); continue
    try:
        j = r.json()
    except ValueError:
        print("%-10s bad json %s" % (aid, txt)); continue
    print("%-10s max=%s min=%s self=%s" % (aid, j.get("max"), j.get("min"),
          (j.get("self") or {}).get("max") if isinstance(j.get("self"), dict) else j.get("self")))
    time.sleep(2)
