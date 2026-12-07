import sys, json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
rows, off = [], 0
while off < 500:
    r = c._request("GET", f"{API}/users/self/alphas?limit=100&offset={off}&status=ACTIVE&order=-dateSubmitted")
    if r.status_code != 200: break
    res = r.json().get("results") or []
    if not res: break
    rows.extend(res); off += 100
    if len(res) < 100: break
print(f"ACTIVE {len(rows)} 条")
print("\n按 region/universe:")
for k, v in collections.Counter(((a.get("settings") or {}).get("region"),
                                 (a.get("settings") or {}).get("universe")) for a in rows).most_common():
    print(f"  {k}: {v}")
print("\n按年:")
for k, v in collections.Counter((a.get("dateSubmitted") or "")[:4] for a in rows).most_common():
    print(f"  {k}: {v}")
print("\n最近 12 条:")
for a in rows[:12]:
    isd, st = a.get("is") or {}, a.get("settings") or {}
    print(f"  {a.get('id')} {st.get('region')}/{st.get('universe')}/D{st.get('delay')} "
          f"Sh={isd.get('sharpe')} Fit={isd.get('fitness')} {(a.get('dateSubmitted') or '')[:10]}")
json.dump([{"id": a.get("id"), "region": (a.get("settings") or {}).get("region"),
            "universe": (a.get("settings") or {}).get("universe"),
            "code": (a.get("regular") or {}).get("code"),
            "sharpe": (a.get("is") or {}).get("sharpe"),
            "fitness": (a.get("is") or {}).get("fitness"),
            "submitted": a.get("dateSubmitted")} for a in rows],
          open(ROOT/"30_runs"/"submitted_alphas.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("\n-> 30_runs/submitted_alphas.json")
