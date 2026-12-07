# -*- coding: utf-8 -*-
"""分辨 correlations 的 429 是账号级还是「未算过」的按条节流。"""
import os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
BRAIN = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
# 已提交并 ACTIVE 的（肯定算过 PC），对比未提交的
for aid, note in (("ZYmpXAKn", "已提交 HKG"), ("GrW21Jj0", "已提交 IND"), ("kqazWx7P", "未提交")):
    r = c._request("GET", "%s/alphas/%s/correlations/prod" % (BRAIN, aid))
    print("%-10s %-10s http=%s body=%r" % (aid, note, r.status_code, (r.text or "")[:80]))
    time.sleep(5)
