# -*- coding: utf-8 -*-
"""RA_CHILD 质量：零 FAIL 的有多少、按区分布、和 e71mL666 的 universe 差异。"""
import sys, json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

rows, off = [], 0
while off < 700:
    r = c._request("GET", f"{API}/users/self/alphas?limit=100&offset={off}&type=RA_CHILD")
    if r.status_code != 200: break
    res = r.json().get("results") or []
    if not res: break
    rows.extend(res); off += 100
    if len(res) < 100: break
print(f"RA_CHILD {len(rows)} 条")

def slim(a):
    isd = a.get("is") or {}; st = a.get("settings") or {}
    return {"id": a.get("id"), "parent": a.get("parent"),
            "region": st.get("region"), "universe": st.get("universe"),
            "sharpe": isd.get("sharpe"), "fitness": isd.get("fitness"),
            "turnover": isd.get("turnover"), "margin": isd.get("margin"),
            "drawdown": isd.get("drawdown"), "long": isd.get("longCount"), "short": isd.get("shortCount"),
            "code": (a.get("regular") or {}).get("code"),
            "checks": isd.get("checks") or []}
out = [slim(a) for a in rows]
json.dump(out, open(ROOT/"30_runs"/"ra_children.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

print("按区:", dict(collections.Counter(r["region"] for r in out)))
print("按 universe:", dict(collections.Counter(r["universe"] for r in out)))
def fails(r): return [c.get("name") for c in r["checks"] if c.get("result") == "FAIL"]
nofail = [r for r in out if not fails(r)]
print(f"\n零 FAIL: {len(nofail)}/{len(out)}")
print("零 FAIL 按区:", dict(collections.Counter(r["region"] for r in nofail)))
print("\nFAIL 项排行:")
for k, v in collections.Counter(n for r in out for n in fails(r)).most_common(10):
    print(f"  {k}: {v}")

print("\n零 FAIL 且 |Sh|>=1.58 且 Fit>=1.0 的:")
good = [r for r in nofail if abs(r["sharpe"] or 0) >= 1.58 and (r["fitness"] or 0) >= 1.0]
print(f"  {len(good)} 条")
good.sort(key=lambda r: -(r["fitness"] or 0))
for r in good[:20]:
    print(f"  {r['id']} {r['region']:>3}/{r['universe']:<10} Sh={r['sharpe']:>5.2f} Fit={r['fitness']:>5.2f} "
          f"TVR={r['turnover']:>6.2%} mg={(r['margin'] or 0)*1e4:>5.1f}bp parent={r['parent']}")
