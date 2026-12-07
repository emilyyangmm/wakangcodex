# -*- coding: utf-8 -*-
"""只读：扫已提交 alpha，统计「真实数据集数量 vs DATA_DIVERSITY 结果」。
用法: py.cmd tools/_dbg_dd.py [最多检查条数，默认120]
"""
import sys, json, collections
sys.path.insert(0, "lib")
from brain_client import BrainClient

API = "https://api.worldquantbrain.com"
LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else 120
c = BrainClient(); c.login()

ids = []
off = 0
while off < 400:
    r = c.get(f"{API}/users/self/alphas?limit=100&offset={off}&status=ACTIVE")
    if r.status_code != 200:
        break
    b = r.json()
    res = b.get("results") or []
    if not res:
        break
    for a in res:
        ids.append(a["id"])
    off += 100
print("ACTIVE 总数:", len(ids))

cnt = collections.Counter()
single_ok = []
for i, aid in enumerate(ids[:LIMIT]):
    d = c.get(f"{API}/alphas/{aid}").json()
    ds = d.get("datasets") or []
    real = [x.get("id") for x in ds
            if x.get("id") and not str(x.get("id")).startswith(("DATA_USAGE", "CLUSTER", "DATA_"))]
    n = len(real)
    is_ = d.get("is") or {}
    dd = None
    for x in (is_.get("checks") or []):
        if x.get("name") == "DATA_DIVERSITY":
            dd = x.get("result")
    cnt[(n, dd)] += 1
    if n <= 1 and dd == "PASS":
        single_ok.append((aid, real, round(is_.get("sharpe") or 0, 2), round(is_.get("fitness") or 0, 2)))
    if i and i % 25 == 0:
        print(f"  ...{i}/{min(LIMIT, len(ids))}", flush=True)

print("\n(数据集数, DATA_DIVERSITY) 分布:")
for k in sorted(cnt, key=lambda x: (x[0], str(x[1]))):
    print("  ", k, cnt[k])
print("\n单数据集且 DATA_DIVERSITY=PASS 的例子:")
for x in single_ok[:12]:
    print("  ", x)
