# -*- coding: utf-8 -*-
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

for aid in ("rK7j22bj", "leajMrJx", "e71mL666"):
    a = c._request("GET", f"{API}/alphas/{aid}").json()
    isd, st = a.get("is") or {}, a.get("settings") or {}
    print("=" * 70)
    print(f"{aid} type={a.get('type')} status={a.get('status')} stage={a.get('stage')}")
    print(f"  origin={json.dumps(a.get('origin'), ensure_ascii=False)}")
    print(f"  settings: region={st.get('region')}/{st.get('universe')} D{st.get('delay')} "
          f"neut={st.get('neutralization')} decay={st.get('decay')} mode={st.get('simulationMode')}")
    print(f"  Sh={isd.get('sharpe')} Fit={isd.get('fitness')} TVR={isd.get('turnover')}")
    print(f"  code: {a.get('regular',{}).get('code')}")
    print("  checks:", [f"{x.get('name')}={x.get('result')}" for x in (isd.get('checks') or [])])
    print(f"  themes={a.get('themes')} pyramids={a.get('pyramids')}")
