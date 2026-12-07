# -*- coding: utf-8 -*-
"""只读体检：给定一批 alpha id，打印类型/数据集/指标/全部非 PASS 检查项。

不调 /check，不重置 PROD_CORRELATION。
用法：./py.cmd tools/triage.py id1 id2 ...
"""
import sys, json
sys.path.insert(0, "lib")
from brain_client import BrainClient

API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

rows = []
for aid in sys.argv[1:]:
    try:
        d = c.get(f"{API}/alphas/{aid}").json()
    except Exception as e:  # noqa: BLE001
        print(f"{aid}: 读取失败 {e}")
        continue
    if d.get("status") == "ERROR" or "id" not in d:
        print(f"{aid}: {str(d)[:120]}")
        continue
    is_ = d.get("is") or {}
    st = d.get("settings") or {}
    ds = sorted({x.get("id") for x in (d.get("classifications") or []) if x.get("id")})
    checks = is_.get("checks") or []
    fails = [(x["name"], x.get("value"), x.get("limit")) for x in checks if x.get("result") == "FAIL"]
    pends = [x["name"] for x in checks if x.get("result") == "PENDING"]
    warns = [x["name"] for x in checks if x.get("result") == "WARNING"]
    print("=" * 78)
    print(f"{aid}  type={d.get('type')}  {st.get('region')}/{st.get('universe')}/d{st.get('delay')} "
          f"decay={st.get('decay')} neut={st.get('neutralization')}")
    print(f"  ds={ds}  pm={d.get('pyramidMultiplier')}  theme={d.get('themes')}")
    print(f"  Sh={is_.get('sharpe')} Fit={is_.get('fitness')} tvr={is_.get('turnover')} "
          f"ret={is_.get('returns')} dd={is_.get('drawdown')} margin={is_.get('margin')}")
    print(f"  long={is_.get('longCount')} short={is_.get('shortCount')}")
    if fails:
        print("  FAIL:", fails)
    if pends:
        print("  PEND:", pends)
    if warns:
        print("  WARN:", warns)
    print("  expr:", (d.get("regular") or {}).get("code", "")[:400])
