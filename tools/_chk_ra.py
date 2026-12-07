# -*- coding: utf-8 -*-
"""查 RA_CHILD 是什么、e71mL666 能不能做 RA。"""
import sys, json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

# 1. 平台 type 分布
for t in ("REGULAR", "RA_CHILD", "SUPER"):
    r = c._request("GET", f"{API}/users/self/alphas?limit=1&offset=0&type={t}")
    print(f"type={t} -> {r.status_code} count={r.json().get('count') if r.status_code==200 else r.text[:80]}")

# 2. 从本地库挑一条 RA_CHILD 看结构
rows = [json.loads(l) for l in (ROOT/"30_runs"/"platform_alphas.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
ra = [r for r in rows if r.get("type") == "RA_CHILD"]
print(f"\n本地 RA_CHILD {len(ra)} 条")
if ra:
    sample = sorted(ra, key=lambda r: -(r.get("fitness") or 0))[:3]
    for r in sample:
        print(f"  {r['id']} {r['region']}/{r['universe']} Sh={r['sharpe']} Fit={r['fitness']} "
              f"mode={r['mode']} code_len={len(r.get('code') or '')}")

# 3. e71mL666 详情
a = c._request("GET", f"{API}/alphas/e71mL666").json()
print(f"\ne71mL666 type={a.get('type')} stage={a.get('stage')} status={a.get('status')}")
print("  top-level keys:", list(a.keys()))
