# -*- coding: utf-8 -*-
"""只读：打印 alpha 的 settings / 表达式 / 指标 / 非 PASS 检查项。"""
import sys, json
sys.path.insert(0, "lib")
from brain_client import BrainClient

c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    d = c.get(f"https://api.worldquantbrain.com/alphas/{aid}").json()
    is_ = d.get("is") or {}
    print("=" * 72)
    print(aid, "type=", d.get("type"))
    print("  expr:", (d.get("regular") or {}).get("code"))
    st = d.get("settings") or {}
    print("  settings:", {k: st.get(k) for k in ("region","universe","delay","decay","neutralization","truncation","instrumentType")})
    print(f"  sh={is_.get('sharpe')} fit={is_.get('fitness')} tvr={is_.get('turnover')} "
          f"ret={is_.get('returns')} dd={is_.get('drawdown')} margin={is_.get('margin')} "
          f"long={is_.get('longCount')} short={is_.get('shortCount')}")
    print("  datasets:", json.dumps(d.get("datasets") or d.get("classifications") or {}, ensure_ascii=False)[:200])
    for x in (is_.get("checks") or []):
        if x.get("result") != "PASS":
            print(f"    {str(x.get('result')):8s} {x.get('name'):26s} val={x.get('value')} lim={x.get('limit')}")
