# -*- coding: utf-8 -*-
"""用年度数据分析 2024 年后的表现，近似预判样本外（OS）质量。

背景
    AQP 比赛按「OS Sharpe」评分；alpha 的 `os.startDate = 2024-01-01`，
    而 IS 回测区间是 2014-01-01 ~ 2023-12-31。
    所以 **2024 / 2025 / 2026 的分年 Sharpe 就是 OS 的近似**。

用法
    python tools/os_preview.py LL5poX0L np7WYgRa 9qWlgoEx
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402


def main(argv=None) -> int:
    aids = argv or ["LL5poX0L"]
    c = BrainClient(); c.login()
    print(f"{'alpha':<10}{'year':>6}{'sharpe':>8}{'fitness':>8}{'returns':>9}{'period':>7}")
    for aid in aids:
        try:
            r = c.get(f"https://api.worldquantbrain.com/alphas/{aid}/recordsets/yearly-stats")
            if r.status_code != 200 or not r.text.strip():
                print(f"{aid:<10}（无年度数据）")
                continue
            j = r.json()
        except Exception as e:
            print(f"{aid:<10} 读取失败 {type(e).__name__}")
            continue
        props = [p.get("name") for p in (j.get("schema") or {}).get("properties", [])]
        idx = {n: i for i, n in enumerate(props)}
        rows = j.get("records") or []
        if not rows:
            print(f"{aid:<10}（空）")
            continue
        for rec in rows:
            def g(name):
                i = idx.get(name)
                return rec[i] if i is not None and i < len(rec) else None
            yr = g("year") or (rec[0] if rec else "?")
            per = rec[-1] if len(rec) > len(props) else g("type") or g("period")
            print(f"{aid:<10}{str(yr):>6}{str(g('sharpe')):>8}{str(g('fitness')):>8}"
                  f"{str(g('returns')):>9}{str(per):>7}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
