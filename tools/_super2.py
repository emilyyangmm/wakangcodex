# -*- coding: utf-8 -*-
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
a = c._request("GET", f"{API}/alphas/vRAe82Xb").json()
print("combo:", json.dumps(a.get("combo"), ensure_ascii=False)[:800])
print("\nselection:", json.dumps(a.get("selection"), ensure_ascii=False)[:800])
print("\nthemes:", json.dumps(a.get("themes"), ensure_ascii=False)[:400])
print("pyramids:", json.dumps(a.get("pyramids"), ensure_ascii=False)[:400])
print("pyramidThemes:", json.dumps(a.get("pyramidThemes"), ensure_ascii=False)[:400])
