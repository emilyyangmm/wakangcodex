# -*- coding: utf-8 -*-
"""Osmosis 组合分析：每个 scope 当作一个子组合，算相关性与夏普，回答「该不该砍掉某个 scope」。

方法
    1. 取当前分配了 osmosisPoints 的 alpha，按 region×delay 分组成 scope 子组合；
    2. 逐条拉 `recordsets/pnl`（**累计** PnL），先差分得到日增量；
    3. 每条先 z-score（等风险贡献），再在 scope 内等权平均 → scope 日收益序列；
    4. 输出：scope 间相关矩阵、各 scope 年化夏普、以及「保留 4 个」vs「砍掉某个」的组合夏普。

为什么必须差分
    `recordsets/pnl` 返回的是累计 PnL。对两条累计曲线直接算相关必然接近 1（同向漂移），
    会得出"全部高度相关"的错误结论 —— 这个坑本项目踩过。

用法
    python tools/osmosis_portfolio.py
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def fetch_pnl(c: BrainClient, aid: str) -> dict[str, float]:
    """返回 {date: 累计pnl}。"""
    for _ in range(3):
        r = c.get(f"{API}/alphas/{aid}/recordsets/pnl")
        if r.status_code == 200 and r.text.strip():
            try:
                j = r.json()
            except Exception:
                return {}
            recs = j.get("records") or []
            out = {}
            for row in recs:
                try:
                    if isinstance(row, dict):
                        out[str(row.get("date"))] = float(row.get("pnl"))
                    elif isinstance(row, (list, tuple)) and len(row) >= 2:
                        out[str(row[0])] = float(row[1])
                except Exception:
                    continue
            return out
        time.sleep(3)
    return {}


def daily(pnl: dict[str, float]) -> dict[str, float]:
    """累计 → 日增量。"""
    ks = sorted(pnl.keys())
    out = {}
    for prev, cur in zip(ks, ks[1:]):
        out[cur] = pnl[cur] - pnl[prev]
    return out


def zscore(series: dict[str, float]) -> dict[str, float]:
    """按波动率缩放（**保留均值**）。

    注意：不能用真正的 z-score（减均值），否则每条序列均值变 0，
    组合后的夏普必然是 0 —— 这个坑第一次跑就踩到了。
    """
    vals = list(series.values())
    if len(vals) < 2:
        return {}
    m = sum(vals) / len(vals)
    var = sum((v - m) ** 2 for v in vals) / len(vals)
    sd = math.sqrt(var) or 1.0
    return {k: v / sd for k, v in series.items()}


def combine(series_list: list[dict[str, float]]) -> dict[str, float]:
    """等权合成（按日期对齐，缺失跳过）。"""
    acc, cnt = defaultdict(float), defaultdict(int)
    for s in series_list:
        for d, v in s.items():
            acc[d] += v
            cnt[d] += 1
    return {d: acc[d] / cnt[d] for d in acc if cnt[d] >= max(1, len(series_list) // 2)}


def corr(a: dict[str, float], b: dict[str, float]) -> float:
    ks = sorted(set(a) & set(b))
    if len(ks) < 50:
        return float("nan")
    xs = [a[k] for k in ks]
    ys = [b[k] for k in ks]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return num / (dx * dy) if dx and dy else float("nan")


def sharpe(series: dict[str, float]) -> float:
    vals = list(series.values())
    if len(vals) < 60:
        return float("nan")
    m = sum(vals) / len(vals)
    var = sum((v - m) ** 2 for v in vals) / (len(vals) - 1)
    sd = math.sqrt(var)
    return (m / sd * math.sqrt(252)) if sd else float("nan")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-points", type=int, default=1)
    a = ap.parse_args(argv)

    c = BrainClient(); c.login()
    rows, off = [], 0
    while True:
        r = c.get(f"{API}/users/self/alphas",
                  params={"limit": 50, "offset": off, "status": "ACTIVE"})
        if r.status_code != 200:
            break
        page = r.json().get("results", [])
        if not page:
            break
        rows += page
        off += 50
        if len(page) < 50:
            break

    groups = defaultdict(list)
    for x in rows:
        if (x.get("osmosisPoints") or 0) >= a.min_points:
            st = x.get("settings") or {}
            groups[(st.get("region"), st.get("delay"))].append(x["id"])

    print(f"分配中的 scope：{len(groups)} 个，共 {sum(len(v) for v in groups.values())} 条")
    scopes = {}
    for key, ids in sorted(groups.items(), key=str):
        series_list = []
        for i, aid in enumerate(ids, 1):
            p = fetch_pnl(c, aid)
            d = daily(p)
            z = zscore(d)
            if z:
                series_list.append(z)
            print(f"  {key} [{i}/{len(ids)}] {aid} {len(d)} 天")
            time.sleep(0.15)
        if series_list:
            scopes[key] = combine(series_list)

    names = list(scopes.keys())
    print("\n=== 各 scope 年化夏普（等权组合）===")
    for k in names:
        print(f"  {k[0]}/D{k[1]}: {sharpe(scopes[k]):.2f}")

    print("\n=== scope 间日收益相关性（差分后）===")
    print("        " + "".join(f"{k[0]:>8}" for k in names))
    for k1 in names:
        row = f"  {k1[0]:<6}"
        for k2 in names:
            v = corr(scopes[k1], scopes[k2]) if k1 != k2 else 1.0
            row += f"{v:>8.2f}"
        print(row)

    print("\n=== 组合夏普：保留全部 vs 砍掉某个 ===")
    allc = combine(list(scopes.values()))
    print(f"  保留 {len(names)} 个: {sharpe(allc):.2f}")
    for drop in names:
        rest = [v for k, v in scopes.items() if k != drop]
        if len(rest) >= 3:
            print(f"  砍掉 {drop[0]}/D{drop[1]}: {sharpe(combine(rest)):.2f}")

    print("\n口径：每条先 z-score（等风险），scope 内等权，scope 间等权；"
          "夏普按日收益 × √252。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
