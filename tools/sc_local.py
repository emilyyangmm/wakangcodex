# -*- coding: utf-8 -*-
"""本地自相关：候选 vs 已提交池，逐日 PnL 的 Pearson 相关。

用法
    ./py.cmd -u tools/sc_local.py 2r5JGPkJ O0WoWnk1 9qlJGqLq
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

CACHE = Path("30_runs/_pnl_cache.json")
# 我已提交 / 在池里的 alpha（可随时补）
MINE = ["d5adErpx", "GrmA3j6J", "qM7bQ9qZ", "wpnW5Wxv", "GrW21Jj0"]


def load() -> dict:
    return json.loads(CACHE.read_text(encoding="utf-8"))


def corr(a: dict, b: dict) -> tuple[float, int]:
    common = sorted(set(a) & set(b))
    if len(common) < 200:
        return float("nan"), len(common)
    xa = [a[d] for d in common]
    xb = [b[d] for d in common]
    # 用日变化（PnL 差分）算相关，与平台口径更接近
    da = [xa[i] - xa[i - 1] for i in range(1, len(xa))]
    db = [xb[i] - xb[i - 1] for i in range(1, len(xb))]
    n = len(da)
    ma, mb = sum(da) / n, sum(db) / n
    va = sum((v - ma) ** 2 for v in da) ** 0.5
    vb = sum((v - mb) ** 2 for v in db) ** 0.5
    if va == 0 or vb == 0:
        return float("nan"), n
    cov = sum((da[i] - ma) * (db[i] - mb) for i in range(n))
    return cov / (va * vb), n


def main() -> None:
    ids = sys.argv[1:]
    cache = load()
    have = [m for m in MINE if m in cache]
    print(f"缓存 {len(cache)} 条；已提交池命中 {len(have)}/{len(MINE)}: {have}")
    missing = [m for m in MINE if m not in cache]
    if missing:
        print(f"  （缺 PnL，跳过）{missing}")
    print(f"\n{'候选':<12} " + " ".join(f"{m:>10}" for m in have) + "   最大")
    for aid in ids:
        if aid not in cache:
            print(f"{aid:<12} 无 PnL 缓存")
            continue
        vals = []
        for m in have:
            c, n = corr(cache[aid], cache[m])
            vals.append(c)
        mx = max([v for v in vals if v == v], default=float("nan"))
        cells = " ".join(f"{v:>10.4f}" if v == v else f"{'-':>10}" for v in vals)
        flag = "PASS" if mx == mx and mx <= 0.70 else "FAIL"
        print(f"{aid:<12} {cells}   {mx:.4f} {flag}")


if __name__ == "__main__":
    main()
