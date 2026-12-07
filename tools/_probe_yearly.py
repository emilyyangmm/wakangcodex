# -*- coding: utf-8 -*-
"""只读：拉逐年统计（不占 /check 桶）。"""
import os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    print("="*72); print(aid)
    for r in c.get_alpha_yearly_stats(aid):
        print("  %s  sh=%5.2f fit=%5.2f tvr=%5.1f%% ret=%6.1f%% dd=%5.1f%%" % (
            r.get("year"), r.get("sharpe") or 0, r.get("fitness") or 0,
            (r.get("turnover") or 0)*100, (r.get("returns") or 0)*100, (r.get("drawdown") or 0)*100))
    time.sleep(2)
