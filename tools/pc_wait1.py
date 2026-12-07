# -*- coding: utf-8 -*-
"""耐心版 PC 探测：单条 alpha，长重试（最多 15 轮 × 20s）。

平台算 prod correlation 直方图是按需的，新 alpha 首次请求常返回 200 + 空 body，
排队久了要等几分钟。pc_scan.py 的 6 轮不够时可以换这个。

用法：./py.cmd tools/pc_wait1.py gJrk9KK0
"""
import sys, json, time
sys.path.insert(0, "lib")
from brain_client import BrainClient

API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

for aid in sys.argv[1:]:
    got = None
    for i in range(15):
        r = c._request("GET", f"{API}/alphas/{aid}/correlations/prod")
        if r.status_code == 200 and r.content:
            try:
                d = json.loads(r.content.decode("utf-8"))
            except Exception:  # noqa: BLE001
                d = {}
            if d.get("records"):
                got = d
                break
        print(f"  {aid} 第 {i + 1} 轮空，等 20s", flush=True)
        time.sleep(20)
    if not got:
        print(f"{aid}: 15 轮都没取到")
        continue
    mx, mn = got.get("max"), got.get("min")
    worst = max(abs(mx or 0), abs(mn or 0))
    print(f"{aid}  max={mx}  min={mn}  worst={worst:.4f}  "
          f"{'PASS' if worst <= 0.7 else 'FAIL'}")
    for rec in got["records"]:
        if (rec[2] or 0) > 0 and abs(rec[1]) >= 0.5:
            print("   桶", rec)
