# -*- coding: utf-8 -*-
"""统计我们的算子覆盖率：用了哪些、漏了哪些（六维里的 "Operators used"）。

做法
    1. 从平台拉全量算子名（/operators）
    2. 抽样拉我们 alpha 的表达式
    3. 用「算子名(」做词法匹配，统计使用次数
    4. 输出：已用 / 未用的可用户算子清单

用法
    python tools/op_coverage.py --sample 300
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=300)
    ap.add_argument("--out", default="30_runs/op_coverage.json")
    a = ap.parse_args()

    c = BrainClient(); c.login()

    # 1) 算子表
    ops, off = [], 0
    while True:
        r = c.get(f"{API}/operators", params={"limit": 100, "offset": off})
        if r.status_code != 200:
            break
        try:
            page = r.json().get("results", [])
        except Exception:  # noqa: BLE001
            break
        if not page:
            break
        ops += page
        off += 100
        if len(page) < 100 or off >= 2000:
            break
    names = sorted({o.get("name") for o in ops if o.get("name")})
    scopes = {o.get("name"): (o.get("scope") or []) for o in ops}
    regular_ok = [n for n in names
                  if not scopes.get(n) or "REGULAR" in scopes.get(n)
                  or "COMBO" not in scopes.get(n)]
    print(f"平台算子总数: {len(names)}；可用于 REGULAR: {len(regular_ok)}")

    # 2) 抽样我们的表达式
    rows, off = [], 0
    while len(rows) < a.sample:
        r = c.get(f"{API}/users/self/alphas",
                  params={"limit": 100, "offset": off, "order": "-dateCreated"})
        if r.status_code != 200:
            break
        page = r.json().get("results", [])
        if not page:
            break
        rows += page
        off += 100
        if off >= 2000:
            break

    used = Counter()
    codes = []
    for x in rows[:a.sample]:
        d = c.get(f"{API}/alphas/{x['id']}")
        if d.status_code != 200:
            continue
        try:
            code = (d.json().get("regular") or {}).get("code", "")
        except Exception:  # noqa: BLE001
            continue
        codes.append(code)
        for n in names:
            if re.search(r"\b" + re.escape(n) + r"\s*\(", code):
                used[n] += 1

    missing = [n for n in regular_ok if n not in used]
    print(f"\n抽样 {len(codes)} 条表达式；用过 {len(used)} 个算子")
    print("使用最多:", used.most_common(10))
    print(f"\n未使用的可用户算子（{len(missing)} 个）:")
    for i in range(0, len(missing), 6):
        print("  " + "  ".join(f"{m:<24}" for m in missing[i:i + 6]))

    p = ROOT / a.out
    p.write_text(json.dumps({"used": used, "missing": missing, "total": len(names)},
                            ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n→ {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
