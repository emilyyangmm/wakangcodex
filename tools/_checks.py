import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/"lib")); sys.path.insert(0, str(ROOT/"tools"))
from brain_client import BrainClient
import read_candidates as rc
c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    d = rc.get_ready(c, f"{rc.API}/alphas/{aid}") or {}
    m = d.get("is") or {}
    print(f"== {aid}  Sh={m.get('sharpe')} Fit={m.get('fitness')} tvr={m.get('turnover')} margin={m.get('margin')}")
    for x in m.get("checks") or []:
        print(f"   {x.get('name'):26} {x.get('result'):8} value={x.get('value')} limit={x.get('limit')}")
