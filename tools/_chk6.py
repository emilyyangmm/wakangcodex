# -*- coding: utf-8 -*-
"""核实 6 个 momentum 字段候选的真实状态：有没有被提交。"""
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
ids = ["RR537a5b","9qGvjKq9","N1KwbKVo","WjYqbknj","pwWXN9Nq","kq87LRKg",
       "pwWXREYg","omPpNPW6","A1LWlaxw"]
for aid in ids:
    r = c._request("GET", f"{API}/alphas/{aid}")
    if r.status_code != 200:
        print(f"{aid}: {r.status_code} {r.text[:80]}"); continue
    a = r.json(); isd, st = a.get("is") or {}, a.get("settings") or {}
    print(f"{aid} status={a.get('status')} type={a.get('type')} {st.get('region')}/{st.get('universe')} "
          f"decay={st.get('decay')} Sh={isd.get('sharpe')} Fit={isd.get('fitness')} TVR={isd.get('turnover')} "
          f"提交={a.get('dateSubmitted')}")
    print(f"    code: {(a.get('regular') or {}).get('code')}")
