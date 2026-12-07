# -*- coding: utf-8 -*-
"""只读：对一条 alpha 真打 /check，输出完整 checks（含 PC/SC/MATCHES_THEMES 原文）。
遵守节流：一次只打 1 条，调用方自己控制间隔。"""
import json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
c = BrainClient(); c.login()
aid = sys.argv[1]
t0 = time.time()
j = c._check_poll(aid)
print("耗时 %.0fs" % (time.time() - t0))
if not j:
    print("check 无返回（节流或未就绪）"); sys.exit(2)
isd = j.get("is") or {}
print("sh=%s fit=%s tvr=%s margin=%s" % (isd.get("sharpe"), isd.get("fitness"),
      isd.get("turnover"), isd.get("margin")))
print("-"*88)
for ck in isd.get("checks") or []:
    print("[%-7s] %-40s %-10s | %-10s | %s" % (ck.get("result"), ck.get("name"),
          ck.get("value"), ck.get("limit"), (ck.get("message") or "")[:90]))
fails = [ck.get("name") for ck in (isd.get("checks") or []) if ck.get("result") == "FAIL"]
warns = [ck.get("name") for ck in (isd.get("checks") or []) if ck.get("result") == "WARNING"]
print("-"*88)
print("FAIL:", fails)
print("WARNING:", warns)
