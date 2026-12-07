# -*- coding: utf-8 -*-
"""找最近创建的 RA_PARENT，打印其 children 指标。"""
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
r = c._request("GET", f"{API}/users/self/alphas?limit=4&offset=0&type=RA_PARENT&order=-dateCreated")
res = r.json().get("results") or []
for p in res:
    st = p.get("settings") or {}
    print("=" * 70)
    print(f"{p.get('id')} created={p.get('dateCreated')} decay={st.get('decay')} neut={st.get('neutralization')}")
    print("  code:", (p.get("regular") or {}).get("code"))
    kids = p.get("children") or []
    print("  children:", kids)
    for kid in kids:
        a = c._request("GET", f"{API}/alphas/{kid}").json()
        isd = a.get("is") or {}; ks = a.get("settings") or {}
        fails = [x.get("name") for x in (isd.get("checks") or []) if x.get("result") == "FAIL"]
        sub = next((x.get("value") for x in (isd.get("checks") or []) if x.get("name") == "LOW_SUB_UNIVERSE_SHARPE"), None)
        print(f"    {kid} {ks.get('region'):>3}/{ks.get('universe'):<10} Sh={isd.get('sharpe')} Fit={isd.get('fitness')} "
              f"TVR={isd.get('turnover')} mg={(isd.get('margin') or 0)*1e4:.2f}bp dd={isd.get('drawdown')} sub={sub} FAIL={fails}")
