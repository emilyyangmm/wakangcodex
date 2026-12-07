# -*- coding: utf-8 -*-
import json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
BRAIN = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
AID = "3qGMP7NP"
for i in range(5):
    r = c._request("GET", "%s/alphas/%s/recordsets/yearly-stats" % (BRAIN, AID))
    body = (r.text or "").strip()
    print("try%d http=%s retry=%s len=%d" % (i, r.status_code, r.headers.get("Retry-After"), len(body)))
    if body:
        j = json.loads(body)
        print("   keys:", list(j) if isinstance(j, dict) else type(j))
        print("   raw:", body[:600])
        break
    time.sleep(15)
