# -*- coding: utf-8 -*-
"""只读：查 AQP202611 竞赛现状（11-30 截止，剩 2 天）。"""
import json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for path in ("competitions/AQP202611", "competitions"):
    r = c._request("GET", "%s/%s" % (API, path))
    print("[%s] http=%s" % (path, r.status_code))
    print("   ", (r.text or "")[:500])
