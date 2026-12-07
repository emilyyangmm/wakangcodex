# -*- coding: utf-8 -*-
"""只读：查两个 ARC 父 alpha 到底有没有 children。"""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for aid in ("np6wabQd", "QPWm0OdK"):
    d = c.get_alpha_details(aid)
    print("="*16, aid)
    print("  status:", d.get("status"), "type:", d.get("type"), "color:", d.get("color"))
    print("  settings:", json.dumps(d.get("settings"), ensure_ascii=False)[:220])
    isd = d.get("is") or {}
    print("  sh=%s fit=%s tvr=%s" % (isd.get("sharpe"), isd.get("fitness"), isd.get("turnover")))
    for path in ("children", "alphas"):
        r = c._request("GET", "%s/alphas/%s/%s" % (API, aid, path))
        print("  /%s http=%s body=%r" % (path, r.status_code, (r.text or "")[:300]))
