# -*- coding: utf-8 -*-
"""诊断 /alphas/{id}/correlations/prod 的真实返回（状态码 + body 长度）。"""
import sys, json, time
sys.path.insert(0, "lib")
from brain_client import BrainClient

API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
aid = sys.argv[1] if len(sys.argv) > 1 else "kq8EwdYd"
for i in range(6):
    r = c._request("GET", f"{API}/alphas/{aid}/correlations/prod")
    body = r.content or b""
    print(f"[{i}] status={r.status_code} len={len(body)} "
          f"ctype={r.headers.get('Content-Type')} retry={r.headers.get('Retry-After')}")
    if body:
        print("    body:", body.decode("utf-8", "replace")[:300])
        if r.status_code == 200:
            break
    time.sleep(20)
