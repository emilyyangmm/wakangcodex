import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/"lib"))
from brain_client import BrainClient
c = BrainClient(); c.login()
for sid in sys.argv[1:]:
    r = c._request("GET", f"https://api.worldquantbrain.com/simulations/{sid}")
    ra = r.headers.get("Retry-After")
    print(sid, r.status_code, "Retry-After=", ra, (r.text or "")[:300])
