# -*- coding: utf-8 -*-
"""RA_PARENT 全貌：多少条、settings 规律、children 数量、通过率。"""
import sys, json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for t in ("RA_PARENT", "RA_CHILD", "SUPER", "REGULAR"):
    r = c._request("GET", f"{API}/users/self/alphas?limit=1&offset=0&type={t}")
    print(f"type={t} -> count={r.json().get('count') if r.status_code==200 else r.text[:60]}")

rows, off = [], 0
while off < 300:
    r = c._request("GET", f"{API}/users/self/alphas?limit=100&offset={off}&type=RA_PARENT")
    if r.status_code != 200: break
    res = r.json().get("results") or []
    if not res: break
    rows.extend(res); off += 100
    if len(res) < 100: break
print(f"\nRA_PARENT {len(rows)} 条")
print("settings 组合:", dict(collections.Counter(
    ((a.get("settings") or {}).get("region"), (a.get("settings") or {}).get("universe")) for a in rows)))
print("children 数量分布:", dict(collections.Counter(len(a.get("children") or []) for a in rows)))
print("status:", dict(collections.Counter(a.get("status") for a in rows)))
print("\n前 8 条:")
for a in rows[:8]:
    st = a.get("settings") or {}
    print(f"  {a.get('id')} {st.get('region')}/{st.get('universe')} decay={st.get('decay')} "
          f"children={len(a.get('children') or [])} code={(a.get('regular') or {}).get('code','')[:70]}")
