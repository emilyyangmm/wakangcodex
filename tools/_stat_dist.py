import sys, json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for st in ("ACTIVE", "SUBMITTED", "DECOMMISSIONED", "UNSUBMITTED"):
    r = c._request("GET", f"{API}/users/self/alphas?limit=1&offset=0&status={st}")
    print(f"status={st} -> {r.status_code} count={r.json().get('count') if r.status_code==200 else r.text[:80]}")
# 不带 status，按提交时间排序看有没有已提交的
r = c._request("GET", f"{API}/users/self/alphas?limit=5&offset=0&order=-dateSubmitted")
if r.status_code == 200:
    for a in (r.json().get("results") or []):
        print("  ", a.get("id"), a.get("status"), a.get("dateSubmitted"))
