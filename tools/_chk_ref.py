import sys, json
sys.path.insert(0, "lib")
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for aid in ("rK5ePajo",):
    a = c._request("GET", f"{API}/alphas/{aid}").json()
    isd, st = a.get("is") or {}, a.get("settings") or {}
    print(f"{aid} status={a.get('status')} {st.get('region')}/{st.get('universe')} decay={st.get('decay')} "
          f"Sh={isd.get('sharpe')} Fit={isd.get('fitness')} TVR={isd.get('turnover')}")
    print("  code:", (a.get("regular") or {}).get("code"))
    for ck in (isd.get("checks") or []):
        if ck.get("name") in ("PROD_CORRELATION", "SELF_CORRELATION"):
            print(f"    [{ck.get('result')}] {ck.get('name')} value={ck.get('value')} limit={ck.get('limit')}")
