import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for aid in ("6XG7zo37", "e71mL666"):
    r = c._request("GET", f"{API}/alphas/{aid}")
    a = r.json(); isd = a.get("is") or {}; st = a.get("settings") or {}
    print("=" * 66)
    print(f"{aid} decay={st.get('decay')}  Sh={isd.get('sharpe')} Fit={isd.get('fitness')} "
          f"TVR={isd.get('turnover')} margin={isd.get('margin')} ret={isd.get('returns')} dd={isd.get('drawdown')}")
    for ck in (isd.get("checks") or []):
        res = ck.get("result")
        if res in ("FAIL", "WARNING") or ck.get("name") in (
                "LOW_SUB_UNIVERSE_SHARPE", "IS_LADDER_SHARPE", "CLUSTER_TEST"):
            print(f"    [{res}] {ck.get('name')} value={ck.get('value')} limit={ck.get('limit')}")
