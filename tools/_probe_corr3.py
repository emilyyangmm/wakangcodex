# -*- coding: utf-8 -*-
import os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
BRAIN = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
AID = "kqazWx7P"

r = c._request("GET", "%s/alphas/%s" % (BRAIN, AID))
print("alpha 详情 http=%s" % r.status_code)

r = c._request("GET", "%s/alphas/%s/self-correlation" % (BRAIN, AID))
print("self-correlation http=%s body=%r" % (r.status_code, (r.text or "")[:120]))

print("等 60 秒再打一次 prod …")
time.sleep(60)
r = c._request("GET", "%s/alphas/%s/correlations/prod" % (BRAIN, AID))
print("prod http=%s body=%r" % (r.status_code, (r.text or "")[:160]))
if r.status_code == 200 and (r.text or "").strip():
    j = r.json(); print("  max=%s min=%s n=%s" % (j.get("max"), j.get("min"), len(j.get("records") or [])))
