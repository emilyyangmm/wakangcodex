import sys, json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for aid in ("vRAe82Xb", "O0Jl0Ybp", "xAlqAk0q", "e71mL666"):
    a = c._request("GET", f"{API}/alphas/{aid}").json()
    print(f"{aid}: type={a.get('type')} code_len={len((a.get('regular') or {}).get('code') or '')}")
# 统计 type 分布
cnt = collections.Counter()
for t in ("REGULAR", "SUPER"):
    r = c._request("GET", f"{API}/users/self/alphas?limit=1&offset=0&status=UNSUBMITTED&type={t}&is.fitness>=0.8")
    print(f"type={t} -> {r.status_code} count={r.json().get('count') if r.status_code==200 else r.text[:80]}")
