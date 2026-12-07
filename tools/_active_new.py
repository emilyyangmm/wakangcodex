# -*- coding: utf-8 -*-
"""拉最近提交的 ACTIVE alpha，看昨天（11-25）交了哪几条。"""
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
rows, off = [], 0
while off < 400:
    r = c._request("GET", f"{API}/users/self/alphas?limit=100&offset={off}&status=ACTIVE&order=-dateSubmitted")
    if r.status_code != 200: break
    res = r.json().get("results") or []
    if not res: break
    rows.extend(res); off += 100
    if len(res) < 100: break
print(f"ACTIVE 共 {len(rows)} 条\n")
print("=== 最近 12 条提交 ===")
for a in rows[:12]:
    isd, st = a.get("is") or {}, a.get("settings") or {}
    print(f"  {a.get('id')} {st.get('region')}/{st.get('universe')}/D{st.get('delay')} "
          f"decay={st.get('decay')} Sh={isd.get('sharpe')} Fit={isd.get('fitness')} "
          f"TVR={isd.get('turnover')} 提交={a.get('dateSubmitted')}")
    print(f"      code: {(a.get('regular') or {}).get('code')}")
json.dump([{"id": a.get("id"), "region": (a.get("settings") or {}).get("region"),
            "universe": (a.get("settings") or {}).get("universe"),
            "code": (a.get("regular") or {}).get("code"),
            "sharpe": (a.get("is") or {}).get("sharpe"),
            "fitness": (a.get("is") or {}).get("fitness"),
            "turnover": (a.get("is") or {}).get("turnover"),
            "submitted": a.get("dateSubmitted")} for a in rows],
          open(ROOT/"30_runs"/"submitted_alphas.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("\n-> 已更新 30_runs/submitted_alphas.json")
