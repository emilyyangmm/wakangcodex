import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for aid in ("vRAe82Xb", "O0Jl0Ybp"):
    a = c._request("GET", f"{API}/alphas/{aid}").json()
    isd = a.get("is") or {}; st = a.get("settings") or {}
    print("=" * 66)
    print(f"{aid} mode={st.get('simulationMode')} {st.get('region')}/{st.get('universe')}/D{st.get('delay')}")
    print(f"  decay={st.get('decay')} neut={st.get('neutralization')} trunc={st.get('truncation')} maxTrade={st.get('maxTrade')}")
    print(f"  Sh={isd.get('sharpe')} Fit={isd.get('fitness')} TVR={isd.get('turnover')} margin={isd.get('margin')} dd={isd.get('drawdown')}")
    print(f"  long={isd.get('longCount')} short={isd.get('shortCount')} pnl={isd.get('pnl')}")
    print(f"  code: {a.get('regular',{}).get('code')}")
    print("  checks:")
    for ck in (isd.get("checks") or []):
        print(f"    [{ck.get('result')}] {ck.get('name')} value={ck.get('value')} limit={ck.get('limit')}")
