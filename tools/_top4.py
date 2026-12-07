# -*- coding: utf-8 -*-
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for aid in ("npawKExE", "Jj8RgpP2", "omaQ38Z2", "QP0mEgWp"):
    a = c._request("GET", f"{API}/alphas/{aid}").json()
    isd, st = a.get("is") or {}, a.get("settings") or {}
    print("=" * 74)
    print(f"{aid} {st.get('region')}/{st.get('universe')}/D{st.get('delay')} decay={st.get('decay')} "
          f"neut={st.get('neutralization')} trunc={st.get('truncation')} mode={st.get('simulationMode')}")
    print(f"  Sh={isd.get('sharpe')} Fit={isd.get('fitness')} TVR={isd.get('turnover')} "
          f"mg={(isd.get('margin') or 0)*1e4:.2f}bp dd={isd.get('drawdown')} ret={isd.get('returns')}")
    print(f"  code: {(a.get('regular') or {}).get('code')}")
    print(f"  classifications: {json.dumps(a.get('classifications'), ensure_ascii=False)}")
    for ck in (isd.get("checks") or []):
        print(f"    [{ck.get('result')}] {ck.get('name')} value={ck.get('value')} limit={ck.get('limit')}")
