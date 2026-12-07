# -*- coding: utf-8 -*-
"""只读：看 correlations 429 的响应头，判断冷却时长。"""
import os, sys, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
r = c._request("GET", "%s/alphas/RR537a5b/correlations/prod" % API)
print("status:", r.status_code)
print("headers:", json.dumps(dict(r.headers), ensure_ascii=False, indent=1))
print("body:", (r.text or "")[:300])
