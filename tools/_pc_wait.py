# -*- coding: utf-8 -*-
"""只读：轮询 PC 直到算出（200+非空）或超时。"""
import os, sys, json, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
aid = sys.argv[1]
deadline = time.time() + float(sys.argv[2] if len(sys.argv) > 2 else 300)
while time.time() < deadline:
    r = c._request("GET", "%s/alphas/%s/correlations/prod" % (API, aid))
    body = (r.text or "").strip()
    if r.status_code == 200 and body:
        try:
            j = json.loads(body)
        except ValueError:
            print("非 JSON:", body[:120]); break
        print("%-10s PC(max)=%s  min=%s" % (aid, j.get("max"), j.get("min")))
        sys.exit(0)
    if r.status_code != 200:
        wait = int(r.headers.get("RateLimit-Reset") or 26) + 2
        print("http=%s 等 %ss" % (r.status_code, wait)); time.sleep(wait); continue
    print("还在算… %.0fs" % (deadline - time.time()))
    time.sleep(20)
print("%-10s 超时未算出" % aid)
