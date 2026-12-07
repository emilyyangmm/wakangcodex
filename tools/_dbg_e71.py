import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for aid in ("e71mL666",):
    r = c._request("GET", f"{API}/alphas/{aid}")
    a = r.json(); isd = a.get("is") or {}; st = a.get("settings") or {}
    print(f"{aid} mode={st.get('simulationMode')} decay={st.get('decay')} neut={st.get('neutralization')}")
    print(f"  Sh={isd.get('sharpe')} Fit={isd.get('fitness')} TVR={isd.get('turnover')}")
    print(f"  margin={isd.get('margin')} ret={isd.get('returns')} dd={isd.get('drawdown')}")
    print(f"  long={isd.get('longCount')} short={isd.get('shortCount')}")
    for ck in (isd.get("checks") or []):
        print(f"    [{ck.get('result')}] {ck.get('name')} value={ck.get('value')} limit={ck.get('limit')}")
