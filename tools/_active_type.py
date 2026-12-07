# -*- coding: utf-8 -*-
"""已提交(ACTIVE)的 alpha 是什么 type？RA_CHILD 会不会从 REGULAR 变来？"""
import sys, json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
rows, off = [], 0
while off < 500:
    r = c._request("GET", f"{API}/users/self/alphas?limit=100&offset={off}&status=ACTIVE")
    if r.status_code != 200: break
    res = r.json().get("results") or []
    if not res: break
    rows.extend(res); off += 100
    if len(res) < 100: break
print(f"ACTIVE {len(rows)} 条，type 分布:", dict(collections.Counter(a.get("type") for a in rows)))
print("origin 分布:", dict(collections.Counter(a.get("origin") for a in rows)))
for a in rows[:5]:
    print(f"  {a.get('id')} type={a.get('type')} origin={a.get('origin')} "
          f"classif={json.dumps(a.get('classifications'), ensure_ascii=False)[:80]}")
