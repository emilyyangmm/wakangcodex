# -*- coding: utf-8 -*-
"""探 BRAIN 侧 alpha 总量，不写盘。"""
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

API = "https://api.worldquantbrain.com"
c = BrainClient()
c.login()
print("login ok, user:", c.user_id)

for status in ("UNSUBMITTED", ""):
    q = f"{API}/users/self/alphas?limit=1&offset=0"
    if status:
        q += f"&status={status}"
    r = c._request("GET", q)
    print(f"status={status or 'ALL'} -> {r.status_code}")
    if r.status_code == 200:
        j = r.json()
        print("  count:", j.get("count"), " total:", j.get("total"))
        res = j.get("results") or []
        if res:
            a = res[0]
            print("  sample:", json.dumps({k: a.get(k) for k in ("id","status","sharpe","fitness","turnover","margin","dateCreated")}, ensure_ascii=False))
    else:
        print("  body:", r.text[:300])
