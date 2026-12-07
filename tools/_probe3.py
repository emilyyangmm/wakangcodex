# -*- coding: utf-8 -*-
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
r = c._request("GET", f"{API}/users/self/alphas?limit=2&offset=0&order=-is.fitness&status=UNSUBMITTED")
j = r.json()
print("top keys:", list(j.keys()))
print("count:", j.get("count"))
for a in (j.get("results") or [])[:2]:
    print(json.dumps(a, ensure_ascii=False, indent=1)[:2000])
    print("---")
