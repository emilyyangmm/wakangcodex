# -*- coding: utf-8 -*-
"""只读：体检 XgNlNjbx（option40 call-put IV 差）。"""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
aid = "XgNlNjbx"
d = c.get_alpha_details(aid)
print("status:", d.get("status"), "type:", d.get("type"))
print("settings:", json.dumps(d.get("settings"), ensure_ascii=False))
print("regular:", json.dumps(d.get("regular"), ensure_ascii=False)[:400])
isd = d.get("is") or {}
for k in ("sharpe","fitness","turnover","margin","returns","drawdown","longCount","shortCount","checks"):
    v = isd.get(k)
    if k == "checks":
        continue
    print("  %-12s %s" % (k, v))
print("  --- checks ---")
for ck in isd.get("checks") or []:
    print("   [%s] %-42s %s | %s" % (ck.get("result"), ck.get("name"), ck.get("value"), (ck.get("limit") or "")))
print("  --- yearly ---")
try:
    ys = c.get_alpha_yearly_stats(aid)
    for r in (ys.get("records") or []):
        print("   ", {k: r.get(k) for k in ("year","sharpe","fitness","turnover","returns","drawdown","margin")})
except Exception as e:
    print("   yearly ERR", e)
