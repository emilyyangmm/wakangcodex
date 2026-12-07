# -*- coding: utf-8 -*-
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for pid in ("1YWdvmGR", "3q0RdQbz"):
    a = c._request("GET", f"{API}/alphas/{pid}").json()
    st = a.get("settings") or {}
    print("=" * 66)
    print(f"{pid} type={a.get('type')} {st.get('region')}/{st.get('universe')} decay={st.get('decay')} neut={st.get('neutralization')}")
    print("  code:", (a.get("regular") or {}).get("code"))
    print("  children:", a.get("children"))
    print("  classifications:", json.dumps(a.get("classifications"), ensure_ascii=False))
    print("  themes:", json.dumps(a.get("themes"), ensure_ascii=False))
    print("  pyramids:", json.dumps(a.get("pyramids"), ensure_ascii=False))
    checks = (a.get("is") or {}).get("checks") or []
    print("  checks:", [x.get("name") + "=" + str(x.get("result")) for x in checks])
