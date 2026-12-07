import sys, json
sys.path.insert(0, "lib")
from brain_client import BrainClient
c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    a = c._request("GET", f"https://api.worldquantbrain.com/alphas/{aid}").json()
    print(aid, "->", json.dumps(a.get("settings") or {}, ensure_ascii=False))
