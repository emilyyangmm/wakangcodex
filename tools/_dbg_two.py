# -*- coding: utf-8 -*-
"""只读两条 alpha 的完整指标与设置，不触发 /check。"""
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

for aid in ("xAlqAk0q", "kq8EwdYd"):
    r = c._request("GET", f"{API}/alphas/{aid}")
    if r.status_code != 200:
        print(aid, "->", r.status_code, r.text[:150]); continue
    a = r.json(); isd = a.get("is") or {}; st = a.get("settings") or {}
    print("=" * 70)
    print(f"{aid}  mode={st.get('simulationMode')} region={st.get('region')}/{st.get('universe')}/D{st.get('delay')}")
    print(f"  decay={st.get('decay')} neut={st.get('neutralization')} trunc={st.get('truncation')}")
    print(f"  Sharpe={isd.get('sharpe')} Fit={isd.get('fitness')} TVR={isd.get('turnover')} "
          f"margin={isd.get('margin')} ret={isd.get('returns')} dd={isd.get('drawdown')}")
    print(f"  long={isd.get('longCount')} short={isd.get('shortCount')}")
    print(f"  code: {a.get('regular',{}).get('code')}")
    for ck in (isd.get("checks") or []):
        if ck.get("result") in ("FAIL", "WARNING"):
            print(f"    [{ck.get('result')}] {ck.get('name')} value={ck.get('value')} limit={ck.get('limit')}")
