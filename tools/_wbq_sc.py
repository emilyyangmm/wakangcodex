import json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
from lib.brain_client import BrainClient

CAND = ["j2VzpqzQ", "kq8leanO", "kq8xqMEO", "9qGLoK1d", "mLKM665x", "LL8PWRQ1", "pwWY2Og3",
        "j2VEVaeO", "qM5oA8z1", "WjY6O90G", "0mGqe2dK", "3qGwEJ3z"]
c = BrainClient(); c.login()
out = {}
for aid in CAND:
    try:
        r = c.get("https://api.worldquantbrain.com/alphas/%s/self-correlation" % aid)
        v = r.json().get("value") if r.status_code == 200 else None
        print("%-9s http=%s sc=%s" % (aid, r.status_code, v), flush=True)
        out[aid] = v
    except Exception as exc:  # noqa: BLE001
        print("%-9s ERR %s" % (aid, str(exc)[:70]), flush=True)
        out[aid] = None
    time.sleep(2)
json.dump(out, open("30_runs/_wbq_sc.json", "w", encoding="utf-8"), indent=1)
