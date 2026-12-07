# -*- coding: utf-8 -*-
"""直连 /data-fields 列某数据集在某 region 的字段。
用法: py.cmd tools/_dbg_dsfields.py news_sentiment_nlp USA
"""
import sys, json
sys.path.insert(0, "lib")
from brain_client import BrainClient

API = "https://api.worldquantbrain.com"
ds = sys.argv[1]
region = sys.argv[2] if len(sys.argv) > 2 else "USA"
c = BrainClient(); c.login()

out = []
off = 0
while off < 400:
    url = (f"{API}/data-fields?instrumentType=EQUITY&region={region}&delay=1"
           f"&universe=TOP3000&dataset.id={ds}&limit=50&offset={off}")
    r = c.get(url)
    if r.status_code != 200:
        print("HTTP", r.status_code, r.text[:200])
        break
    b = r.json()
    res = b.get("results") or []
    if not res:
        break
    out.extend(res)
    off += 50
    if off >= (b.get("count") or 0):
        break

print(f"{ds} / {region}: {len(out)} 个字段")
print(f"{'type':<8} {'cov':>6} {'users':>6} {'alphas':>7} {'pm':>5}  field")
for f in sorted(out, key=lambda x: (x.get("userCount") or 0)):
    cov = ((f.get("coverage") or 0))
    print(f"{str(f.get('type')):<8} {cov:6.3f} {f.get('userCount') or 0:6d} "
          f"{f.get('alphaCount') or 0:7d} {(f.get('pyramidMultiplier') or 0):5.2f}  {f.get('id')}")
