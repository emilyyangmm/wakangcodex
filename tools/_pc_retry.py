# -*- coding: utf-8 -*-
"""只读：读 PC，按 RateLimit-Reset 退避。correlations 是独立 24s 桶。"""
import os, sys, json, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    got = False
    for attempt in range(5):
        r = c._request("GET", "%s/alphas/%s/correlations/prod" % (API, aid))
        body = (r.text or "").strip()
        if r.status_code == 200:
            if not body:
                print("%-10s 200 但空 body（还在算）" % aid); break
            try:
                j = json.loads(body)
            except ValueError:
                print("%-10s 200 但非 JSON: %r" % (aid, body[:120])); break
            print("%-10s PC(max)=%s (attempt %d)" % (aid, j.get("max"), attempt + 1))
            got = True; break
        wait = int(r.headers.get("RateLimit-Reset") or 26) + 2
        print("%-10s http=%s 等 %ss %s" % (aid, r.status_code, wait, body[:60]))
        time.sleep(wait)
    if not got:
        print("%-10s 未取到" % aid)
    time.sleep(3)
