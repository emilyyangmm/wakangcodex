import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
tags = ["t85_h005", "t85_h010", "t85_h020", "t85_h040", "t85_t27"]
ids = json.load(open(ROOT/"30_runs"/"ra_tune_085"/"alpha_ids.json", encoding="utf-8"))
for tag, aid in zip(tags, ids):
    a = c._request("GET", f"{API}/alphas/{aid}").json()
    isd, st = a.get("is") or {}, a.get("settings") or {}
    sub = next((x.get("value") for x in (isd.get("checks") or []) if x.get("name") == "LOW_SUB_UNIVERSE_SHARPE"), None)
    print(f"{tag:12s} {aid} decay={st.get('decay')} Sh={isd.get('sharpe')} Fit={isd.get('fitness')} "
          f"TVR={isd.get('turnover')} mg={(isd.get('margin') or 0)*1e4:.2f}bp dd={isd.get('drawdown')} sub={sub}")
