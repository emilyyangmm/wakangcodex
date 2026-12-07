# -*- coding: utf-8 -*-
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

a = c._request("GET", f"{API}/alphas/vRAe82Xb").json()
print("SUPER vRAe82Xb keys:", list(a.keys()))
print("  type:", a.get("type"), " origin:", a.get("origin"))
print("  super:", json.dumps(a.get("super"), ensure_ascii=False)[:500])
print("  regular:", json.dumps(a.get("regular"), ensure_ascii=False)[:300])
print("  classifications:", json.dumps(a.get("classifications"), ensure_ascii=False)[:300])

# 主题列表
for ep in ("/themes", "/users/self/themes"):
    r = c._request("GET", f"{API}{ep}")
    print(f"\n{ep} -> {r.status_code}")
    if r.status_code == 200:
        j = r.json()
        res = j.get("results") if isinstance(j, dict) else j
        if isinstance(res, list):
            for t in res[:40]:
                if isinstance(t, dict):
                    print("   ", t.get("id"), "|", t.get("name"), "|", str(t.get("category"))[:40])
        else:
            print("   ", str(j)[:400])
