# -*- coding: utf-8 -*-
"""打印 prod correlation 直方图原始返回，看有没有更细的分辨率/字段。"""
import sys, json, time
sys.path.insert(0, "lib")
from brain_client import BrainClient

c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    for attempt in range(6):
        r = c._request("GET", f"https://api.worldquantbrain.com/alphas/{aid}/correlations/prod")
        if r.status_code == 200 and r.content:
            d = json.loads(r.content.decode("utf-8"))
            if d.get("records"):
                print("=" * 60)
                print(aid, "keys:", list(d.keys()))
                for k, v in d.items():
                    if k != "records":
                        print(f"  {k} = {v}")
                for rec in d["records"]:
                    if (rec[2] or 0) > 0:
                        print("  bucket", rec)
                break
        time.sleep(15)
    else:
        print("=" * 60)
        print(aid, "取不到")
