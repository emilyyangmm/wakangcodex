# -*- coding: utf-8 -*-
"""只读探针：确认 /correlations/prod|self 能直接给 PC/SC，且不碰 /check。"""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402

BRAIN = "https://api.worldquantbrain.com"
AID = sys.argv[1] if len(sys.argv) > 1 else "kqazWx7P"

c = BrainClient(); c.login()
print("登录 OK", AID)

d = c.get_alpha_details(AID)
is_ = d.get("is") or {}
print("color:", d.get("color"), "status:", d.get("status"))
print("sh=%s fit=%s tvr=%s margin=%s dd=%s" % (
    is_.get("sharpe"), is_.get("fitness"), is_.get("turnover"),
    is_.get("margin"), is_.get("drawdown")))
for ck in is_.get("checks") or []:
    print("   %-28s %-8s value=%s limit=%s" % (ck.get("name"), ck.get("result"),
                                               ck.get("value"), ck.get("limit")))

for kind in ("prod", "self"):
    r = c._request("GET", "%s/alphas/%s/correlations/%s" % (BRAIN, AID, kind))
    print("\n[%s] http=%s retry-after=%s len=%s" % (kind, r.status_code,
          r.headers.get("Retry-After"), len(r.text or "")))
    if r.status_code == 200 and (r.text or "").strip():
        j = r.json()
        print("   max=%s min=%s records=%s" % (j.get("max"), j.get("min"), len(j.get("records") or [])))

y = c.get_alpha_yearly_stats(AID)
print("\nyearly:", [(x.get("year"), x.get("sharpe")) for x in (y or [])][:5])
