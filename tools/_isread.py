# -*- coding: utf-8 -*-
"""读 alpha 的 IS 摘要：sharpe/fitness/turnover/returns/margin + 关键 checks。"""
import sys, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

ids = sys.argv[1:]
c = BrainClient(); c.login()
for aid in ids:
    try:
        d = c.get_alpha_details(aid)
    except Exception as e:
        print(f"{aid} 读取失败 {e}")
        continue
    iss = d.get("is") or {}
    code = (d.get("regular") or {}).get("code", "")
    st = d.get("settings") or {}
    print(f"\n=== {aid} ===")
    print(f"Sh={iss.get('sharpe')} Fit={iss.get('fitness')} Tvr={iss.get('turnover')} "
          f"Ret={iss.get('returns')} Margin={iss.get('margin')}")
    print(f"decay={st.get('decay')} neu={st.get('neutralization')} uni={st.get('universe')}")
    print(f"code: {code[:220]}")
    for ck in (iss.get("checks") or []):
        if ck.get("result") in ("FAIL", "WARNING", "ERROR"):
            print(f"  [{ck.get('result')}] {ck.get('name')} = {ck.get('value')} lim={ck.get('limit')}")
