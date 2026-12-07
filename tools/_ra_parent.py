# -*- coding: utf-8 -*-
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
a = c._request("GET", f"{API}/alphas/Jj87GGpE").json()
for k, v in a.items():
    s = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
    if s in ("null", "[]", "{}", "None", ""):
        continue
    print(f"{k}: {s[:600]}")
