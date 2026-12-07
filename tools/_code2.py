import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/"lib")); sys.path.insert(0, str(ROOT/"tools"))
from brain_client import BrainClient
import read_candidates as rc
c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    d = rc.get_ready(c, f"{rc.API}/alphas/{aid}") or {}
    code = ((d.get("regular") or {}).get("code") or "")
    groups = sorted(set(w for w in ("sector", "industry", "subindustry") if f",{w})" in code))
    print(aid, "len=", len(code), "groups=", groups)
