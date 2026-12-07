# -*- coding: utf-8 -*-
"""只读探针：确认 HKG / IND 的 alpha 在平台 checks 里到底有哪些项。

用途（P3）：`REQUIRED_CHECKS` 里 6 项只要有一项在这些地区不存在，
final_verdict 就会挂 MISSING_xxx pending ⇒ SUBMITTABLE 永远进不去。
这个脚本只发 GET，不耗模拟额度。
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lib"))
os.chdir(ROOT)

from lib.brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"
WANT = {"HKG", "IND", "GBR", "DEU", "GLB", "USA", "ASI", "JPN", "EUR", "CHN", "TWN", "KOR"}


def main():
    c = BrainClient()
    c.login()
    print("登录 OK")
    seen = {}
    for page in range(6):
        r = c._request("GET", f"{API}/users/self/alphas?limit=100&offset={page*100}&order=-dateCreated")
        if r.status_code != 200:
            print("停在第", page, "页", r.status_code)
            break
        rows = r.json().get("results", [])
        if not rows:
            break
        for a in rows:
            st = a.get("settings") or {}
            reg = st.get("region")
            if reg not in seen:
                seen[reg] = []
            if len(seen[reg]) < 3:
                seen[reg].append(a.get("id"))
        if len(rows) < 100:
            break
    print("各地区样本:", {k: v for k, v in seen.items()})

    for reg, ids in seen.items():
        for aid in ids[:2]:
            d = c.get_alpha_details(aid)
            checks = ((d.get("is") or {}).get("checks") or [])
            names = [x.get("name") for x in checks]
            sh = ((d.get("is") or {}).get("sharpe"))
            fit = ((d.get("is") or {}).get("fitness"))
            print(f"\n[{reg}] {aid}  sharpe={sh} fitness={fit}")
            print("   checks:", names)
            for x in checks:
                if x.get("name") in ("LOW_SHARPE", "LOW_FITNESS", "LOW_SUB_UNIVERSE_SHARPE",
                                     "CONCENTRATED_WEIGHT", "LOW_TURNOVER", "HIGH_TURNOVER",
                                     "PROD_CORRELATION", "SELF_CORRELATION"):
                    print(f"     {x['name']:<26} {x.get('result'):<8} value={x.get('value')} limit={x.get('limit')}")


if __name__ == "__main__":
    main()
