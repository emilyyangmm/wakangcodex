# -*- coding: utf-8 -*-
"""只读：查平台 theme 定义，搞清楚 turnover theme 到底要什么。"""
import json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for path in ("themes", "themes?limit=50", "settings/themes", "users/self/themes"):
    r = c._request("GET", "%s/%s" % (API, path))
    print("[%s] http=%s len=%s" % (path, r.status_code, len(r.text or "")))
    if r.status_code == 200 and (r.text or "").strip():
        print("   ", (r.text or "")[:1200])
    print()
