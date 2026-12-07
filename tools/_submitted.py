import sys, json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

rows, off = [], 0
while off < 1000:
    r = c._request("GET", f"{API}/users/self/alphas?limit=100&offset={off}&status=SUBMITTED&order=-is.sharpe")
    if r.status_code != 200:
        print("ERR", r.status_code, r.text[:120]); break
    res = r.json().get("results") or []
    if not res: break
    rows.extend(res); off += 100
    if len(res) < 100: break
print(f"已提交 {len(rows)} 条\n")
cnt = collections.Counter((a.get("settings") or {}).get("region") for a in rows)
print("按区域:", dict(cnt))
print("\n按 universe:", dict(collections.Counter(
    ((a.get("settings") or {}).get("region"), (a.get("settings") or {}).get("universe")) for a in rows)))
print("\n最近 15 条:")
rows.sort(key=lambda a: a.get("dateSubmitted") or "", reverse=True)
for a in rows[:15]:
    isd = a.get("is") or {}; st = a.get("settings") or {}
    print(f"  {a.get('id')} {st.get('region')}/{st.get('universe')}/D{st.get('delay')} "
          f"Sh={isd.get('sharpe')} Fit={isd.get('fitness')} {a.get('dateSubmitted','')[:10]}")
json.dump([{"id": a.get("id"), "region": (a.get("settings") or {}).get("region"),
            "universe": (a.get("settings") or {}).get("universe"),
            "code": (a.get("regular") or {}).get("code"),
            "sharpe": (a.get("is") or {}).get("sharpe"),
            "fitness": (a.get("is") or {}).get("fitness"),
            "submitted": a.get("dateSubmitted")} for a in rows],
          open(ROOT/"30_runs"/"submitted_alphas.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("\n-> 30_runs/submitted_alphas.json")
