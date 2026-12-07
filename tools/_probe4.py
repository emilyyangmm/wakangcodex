# -*- coding: utf-8 -*-
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

tests = [
    "&is.fitness>=1.0",
    "&fitness=1.0",
    "&is.sharpe>=1.58",
    "&sharpe=1.58",
    "&dateCreated>=2026-11-25",
    "&dateCreated>2026-11-24",
]
for t in tests:
    url = f"{API}/users/self/alphas?limit=1&offset=0&order=-is.fitness&status=UNSUBMITTED{t}"
    r = c._request("GET", url)
    tag = t
    if r.status_code == 200:
        j = r.json()
        print(f"{tag:35s} -> 200 count={j.get('count')}")
    else:
        print(f"{tag:35s} -> {r.status_code} {r.text[:100]}")
