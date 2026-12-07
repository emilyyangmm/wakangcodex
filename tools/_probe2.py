# -*- coding: utf-8 -*-
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

r = c._request("GET", f"{API}/users/self/alphas?limit=10&offset=0&order=-is.fitness&status=UNSUBMITTED")
print("order=-is.fitness ->", r.status_code)
j = r.json()
for a in (j.get("results") or [])[:10]:
    print(f"  {a.get('id')} sh={a.get('sharpe')} fit={a.get('fitness')} tvr={a.get('turnover')} margin={a.get('margin')}")
