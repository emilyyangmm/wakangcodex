import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
a = c._request("GET", f"{API}/alphas/2r5XQedw").json()
isd, st = a.get("is") or {}, a.get("settings") or {}
print("type:", a.get("type"), " stage:", a.get("stage"), " status:", a.get("status"))
print("mode:", st.get("simulationMode"), " region:", st.get("region"), "/", st.get("universe"), " decay:", st.get("decay"), " neut:", st.get("neutralization"))
print("code:", (a.get("regular") or {}).get("code"))
print(f"Sh={isd.get('sharpe')} Fit={isd.get('fitness')} TVR={isd.get('turnover')} ret={isd.get('returns')}")
print(f"margin={isd.get('margin')} dd={isd.get('drawdown')} pnl={isd.get('pnl')} book={isd.get('bookSize')}")
print(f"long={isd.get('longCount')} short={isd.get('shortCount')}")
print("checks:")
for ck in (isd.get("checks") or []):
    print(f"  [{ck.get('result')}] {ck.get('name')} value={ck.get('value')} limit={ck.get('limit')}")
