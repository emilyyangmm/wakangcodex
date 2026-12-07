# -*- coding: utf-8 -*-
"""只做两件事，省额度：
   1) mutual-correlation：候选 vs 我唯一已提交的 d5adErpx
   2) /check 全量判据：候选是否 PASS（含 theme / PC / SC）

用法
    ./py.cmd -u tools/final_check.py O0WoWnk1 2r5JGPkJ
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"
BASE = "d5adErpx"          # 已提交、已翻倍 base 的那条


def get_json(s, url, tries=12):
    for i in range(tries):
        r = s.get(url)
        if r.status_code == 200:
            try:
                return r.json()
            except Exception:  # noqa: BLE001
                return {}
        if r.status_code == 429:
            time.sleep(min(8 + i * 4, 40))
            continue
        ra = r.headers.get("Retry-After")
        time.sleep(min(float(ra) if ra else 5 + i * 3, 40))
    return None


def main() -> None:
    ids = sys.argv[1:]
    if not ids:
        print("给至少一个 alpha id")
        return
    c = BrainClient()

    # 1) 与 d5adErpx 的互相关
    q = ",".join([BASE] + ids)
    js = get_json(c.s, f"{API}/alphas/mutual-correlation?alphaIds={q}")
    print("=== mutual-correlation ===")
    print(json.dumps(js, ensure_ascii=False)[:800] if js else "读不到")

    # 2) 逐条 /check
    for aid in ids:
        print(f"\n=== /check {aid} ===")
        j = get_json(c.s, f"{API}/alphas/{aid}/check")
        if not j:
            print("  读不到")
            continue
        checks = (j.get("is") or {}).get("checks") or []
        for ck in checks:
            nm = ck.get("name")
            if not any(k in nm for k in (
                    "SHARPE", "FITNESS", "TURNOVER", "CORRELATION", "SUBMISSION",
                    "THEME", "PYRAMID", "COMPETITION", "WEIGHT", "DIVERSITY",
                    "UNIVERSE", "CLUSTER")):
                continue
            extra = {k: v for k, v in ck.items() if k not in ("name", "result")}
            print(f"  {nm:<28} {ck.get('result'):<9} "
                  f"{json.dumps(extra, ensure_ascii=False)[:220]}")


if __name__ == "__main__":
    main()
