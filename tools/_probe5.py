# -*- coding: utf-8 -*-
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

def cnt(extra):
    url = f"{API}/users/self/alphas?limit=1&offset=0&order=-is.fitness&status=UNSUBMITTED{extra}"
    r = c._request("GET", url)
    if r.status_code == 200:
        return r.json().get("count")
    return f"ERR{r.status_code}"

print("== fitness 区间 ==")
for lo, hi in [(1.0,1.2),(1.2,1.5),(1.5,2.0),(2.0,3.0),(3.0,None)]:
    e = f"&is.fitness>={lo}"
    if hi: e += f"&is.fitness<{hi}"
    print(f"  fit [{lo},{hi}) -> {cnt(e)}")

print("== 叠加 sharpe ==")
for lo in (1.58, 2.0, 3.0):
    print(f"  fit>=1.0 & |sh|>=? sh>={lo} -> {cnt(f'&is.fitness>=1.0&is.sharpe>={lo}')}")
