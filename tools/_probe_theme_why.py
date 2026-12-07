# -*- coding: utf-8 -*-
"""只读：对照「命中 turnover theme」与「没命中」的 alpha，看 MATCHES_THEMES 原文差在哪。"""
import json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
c = BrainClient(); c.login()

for aid in ("78Ggvp7O", "QPW1NVVM", "RR537a5b"):
    d = c.get_alpha_details(aid)
    isd = d.get("is") or {}
    st = d.get("settings") or {}
    print("="*22, aid)
    print("  sh=%s fit=%s tvr=%s  decay=%s neut=%s uni=%s" % (
        isd.get("sharpe"), isd.get("fitness"), isd.get("turnover"),
        st.get("decay"), st.get("neutralization"), st.get("universe")))
    for ck in isd.get("checks") or []:
        if ck.get("name") in ("MATCHES_THEMES", "MATCHES_COMPETITION", "MATCHES_PYRAMID"):
            print("  [%s] result=%s" % (ck.get("name"), ck.get("result")))
            print("      value:", json.dumps(ck.get("value"), ensure_ascii=False)[:600])
