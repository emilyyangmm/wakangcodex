# -*- coding: utf-8 -*-
"""只读：体检 ivs_ind(QPW5dwV5) 与 RR537a5b 的 checks + yearly。"""
import json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
c = BrainClient(); c.login()
for aid in ("QPW5dwV5", "RR537a5b"):
    print("="*70); print(aid)
    d = c.get_alpha_details(aid)
    isd = d.get("is") or {}
    print("  settings:", json.dumps({k: d.get("settings", {}).get(k) for k in
          ("region","universe","delay","decay","neutralization","truncation")}, ensure_ascii=False))
    print("  sh=%s fit=%s tvr=%s margin=%s dd=%s long=%s short=%s" % (
        isd.get("sharpe"), isd.get("fitness"), isd.get("turnover"), isd.get("margin"),
        isd.get("drawdown"), isd.get("longCount"), isd.get("shortCount")))
    for ck in isd.get("checks") or []:
        nm = ck.get("name") or ""
        if nm.startswith(("LOW_","CONCENTRATED","CLUSTER","MATCHES","SELF","PROD","DATA","REGULAR","HIGH_")):
            print("   [%s] %-42s %s | %s" % (ck.get("result"), nm, ck.get("value"), ck.get("limit") or ""))
    time.sleep(1)
    ys = c.get_alpha_yearly_stats(aid)
    print("  --- yearly ---")
    for r in ys:
        print("    %s  sh=%5.2f fit=%5.2f tvr=%5.1f%% ret=%6.1f%% dd=%5.1f%%" % (
            r.get("year"), r.get("sharpe") or 0, r.get("fitness") or 0,
            (r.get("turnover") or 0)*100, (r.get("returns") or 0)*100, (r.get("drawdown") or 0)*100))
    time.sleep(2)
