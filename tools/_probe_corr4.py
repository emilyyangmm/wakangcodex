# -*- coding: utf-8 -*-
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
BRAIN = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for kind in ("prod", "self"):
    r = c._request("GET", "%s/alphas/kqazWx7P/correlations/%s" % (BRAIN, kind))
    print("[%s] http=%s" % (kind, r.status_code))
    for k, v in r.headers.items():
        if k.lower().startswith(("x-", "retry", "ratelimit")):
            print("    %s: %s" % (k, v))
    print("    body=%r" % (r.text or "")[:100])
