# -*- coding: utf-8 -*-
import os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
BRAIN = "https://api.worldquantbrain.com"
AID = "kqazWx7P"
c = BrainClient(); c.login()
for attempt in range(4):
    r = c._request("GET", "%s/alphas/%s/correlations/prod" % (BRAIN, AID))
    print("try%d http=%s body=%r" % (attempt, r.status_code, (r.text or "")[:200]))
    if r.status_code == 200 and (r.text or "").strip():
        j = r.json(); print("   max=%s min=%s n=%s" % (j.get("max"), j.get("min"), len(j.get("records") or [])))
        break
    time.sleep(20)
