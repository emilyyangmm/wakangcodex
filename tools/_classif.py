# -*- coding: utf-8 -*-
"""查 classifications 全貌：RA 是不是某种 classification。"""
import sys, json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

for aid in ("e71mL666", "xAlqAk0q", "kq8EwdYd"):
    a = c._request("GET", f"{API}/alphas/{aid}").json()
    print(f"{aid}: type={a.get('type')} classifications={json.dumps(a.get('classifications'), ensure_ascii=False)}")

# 全量统计 classification id
ids = collections.Counter()
for line in (ROOT/"30_runs"/"platform_alphas.jsonl").read_text(encoding="utf-8").splitlines():
    pass
# 直接查几个已提交的
for aid in ("9qlnn9Qo", "E5QdaZEP", "d5adErpx", "mLaXLE5E"):
    a = c._request("GET", f"{API}/alphas/{aid}").json()
    cl = a.get("classifications") or []
    print(f"{aid}: " + ", ".join(f"{x.get('id')}={x.get('name')}" for x in cl))
