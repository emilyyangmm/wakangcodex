# -*- coding: utf-8 -*-
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
BRAIN = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
AID = "3qGMP7NP"
for path in ("recordsets/yearly-stats", "yearly-stats", "recordsets/pnl"):
    r = c._request("GET", "%s/alphas/%s/%s" % (BRAIN, AID, path))
    print("[%s] http=%s len=%s" % (path, r.status_code, len(r.text or "")))
    if r.status_code == 200:
        j = r.json()
        print("   keys:", list(j)[:8] if isinstance(j, dict) else type(j))
        print("   raw:", (r.text or "")[:500])
    print()
