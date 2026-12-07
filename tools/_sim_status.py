import sys, json
sys.path.insert(0, "lib")
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for sim in sys.argv[1:]:
    r = c._request("GET", f"{API}/simulations/{sim}")
    h = r.headers.get("Retry-After")
    j = r.json() if r.status_code == 200 else {}
    print(f"{sim} -> {r.status_code} retry={h} status={j.get('status')} progress={j.get('progress')} alpha={j.get('alpha')}")
