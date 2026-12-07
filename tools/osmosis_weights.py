# -*- coding: utf-8 -*-
"""Osmosis 点数权重优化：一个 scope 内 100,000 点怎么分到 10 条上。

思路
    点数 = 该 alpha 在 scope 组合里的权重。组合权重影响的是**组合表现**，
    所以问题等价于「给定 10 条日收益序列，怎么配权重让组合夏普最高」。

    每条先按自身波动率归一（风险单位），于是：
        组合夏普 = wᵀs / √(wᵀCw)
    其中 s = 每条的年化夏普，C = 相关矩阵。

    这不是闭式解的直接形式，但用「切点组合」近似：
        w ∝ C⁻¹ s
    再做上下限截断并归一化。

四个方案对比（都在样本内评估，只用于排序，不看绝对值）
    1. equal    等权
    2. sharpe   只按单条夏普加权（不看相关性）
    3. tangency 切点组合 C⁻¹s（理论最优，但最容易过拟合）
    4. blend    0.5×tangency + 0.5×equal（稳健折中，**默认推荐**）

用法
    python tools/osmosis_weights.py                 # 打印对比与建议
    python tools/osmosis_weights.py --apply         # 写入推荐权重
    python tools/osmosis_weights.py --scheme equal --apply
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
TOTAL_POINTS = 100000
MIN_POINT = 1000          # 平台下限是 1，但 1 点没有意义
MAX_WEIGHT = 0.25         # 单条上限 25%，防过度集中
MIN_WEIGHT = 0.02


# ---------- 线性代数（纯 Python） ----------
def mat_inv(m: list[list[float]]) -> list[list[float]]:
    n = len(m)
    a = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(m)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            raise ValueError("矩阵奇异")
        a[col], a[piv] = a[piv], a[col]
        pv = a[col][col]
        a[col] = [v / pv for v in a[col]]
        for r in range(n):
            if r != col and a[r][col] != 0:
                f = a[r][col]
                a[r] = [x - f * y for x, y in zip(a[r], a[col])]
    return [row[n:] for row in a]


def mat_vec(m, v):
    return [sum(x * y for x, y in zip(row, v)) for row in m]


# ---------- 数据 ----------
def fetch_pnl(c: BrainClient, aid: str) -> dict[str, float]:
    for _ in range(3):
        r = c.get(f"{API}/alphas/{aid}/recordsets/pnl")
        if r.status_code == 200 and r.text.strip():
            try:
                recs = r.json().get("records") or []
            except Exception:
                return {}
            out = {}
            for row in recs:
                try:
                    out[str(row[0])] = float(row[1])
                except Exception:
                    continue
            return out
        time.sleep(3)
    return {}


def daily(p: dict[str, float]) -> dict[str, float]:
    ks = sorted(p)
    return {b: p[b] - p[a] for a, b in zip(ks, ks[1:])}


def build(series: list[dict[str, float]]):
    """对齐日期，返回 (日期列表, 每条的日收益列表, 风险归一化系数)。"""
    common = set(series[0])
    for s in series[1:]:
        common &= set(s)
    dates = sorted(common)
    rows, scales = [], []
    for s in series:
        v = [s[d] for d in dates]
        m = sum(v) / len(v)
        sd = math.sqrt(sum((x - m) ** 2 for x in v) / len(v)) or 1.0
        scales.append(sd)
        rows.append([x / sd for x in v])       # 风险归一
    return dates, rows, scales


def stats(rows, w):
    n = len(rows[0])
    port = [sum(w[i] * rows[i][t] for i in range(len(rows))) for t in range(n)]
    m = sum(port) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in port) / n) or 1.0
    return m / sd * math.sqrt(252), sd * math.sqrt(252)


def corr_matrix(rows):
    k = len(rows)
    C = [[1.0] * k for _ in range(k)]
    for i in range(k):
        for j in range(i + 1, k):
            a, b = rows[i], rows[j]
            n = len(a)
            ma, mb = sum(a) / n, sum(b) / n
            num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
            da = math.sqrt(sum((x - ma) ** 2 for x in a))
            db = math.sqrt(sum((y - mb) ** 2 for y in b))
            C[i][j] = C[j][i] = num / (da * db) if da and db else 0.0
    return C


def clip_norm(w):
    k = len(w)
    w = [min(max(x, MIN_WEIGHT), MAX_WEIGHT) for x in w]
    s = sum(w) or 1.0
    w = [x / s for x in w]
    for _ in range(6):
        w = [min(max(x, MIN_WEIGHT), MAX_WEIGHT) for x in w]
        s = sum(w)
        w = [x / s for x in w]
    return w


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scheme", default="blend", choices=["equal", "sharpe", "tangency", "blend"])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--scope", default=None, help="只处理某个 scope，如 GLB")
    a = ap.parse_args(argv)

    c = BrainClient(); c.login()
    rowsA, off = [], 0
    while True:
        r = c.get(f"{API}/users/self/alphas",
                  params={"limit": 50, "offset": off, "status": "ACTIVE"})
        if r.status_code != 200:
            break
        page = r.json().get("results", [])
        if not page:
            break
        rowsA += page
        off += 50
        if len(page) < 50:
            break

    groups = defaultdict(list)
    for x in rowsA:
        if (x.get("osmosisPoints") or 0) >= 1:
            st = x.get("settings") or {}
            groups[(st.get("region"), st.get("delay"))].append(x)

    writes = []
    for key, members in sorted(groups.items(), key=str):
        if a.scope and key[0].upper() != a.scope.upper():
            continue
        print(f"\n{'='*70}\n=== {key[0]}/D{key[1]}  {len(members)} 条 ===")
        ids, series = [], []
        for m in members:
            d = daily(fetch_pnl(c, m["id"]))
            if len(d) > 300:
                ids.append(m["id"])
                series.append(d)
            time.sleep(0.12)
        if len(ids) < 2:
            print("  数据不足，跳过")
            continue

        dates, rows, scales = build(series)
        k = len(ids)
        C = corr_matrix(rows)
        s = [stats(rows, [1.0 if i == j else 0.0 for j in range(k)])[0] for i in range(k)]

        print(f"  {'alpha':<10}{'年化夏普':>9}")
        for i, aid in enumerate(ids):
            print(f"  {aid:<10}{s[i]:>9.2f}")

        print("\n  两两相关性（>0.7 说明同质，权重应压）：")
        for i in range(k):
            for j in range(i + 1, k):
                if abs(C[i][j]) >= 0.4:
                    print(f"    {ids[i]} ~ {ids[j]}: {C[i][j]:+.2f}")

        schemes = {}
        schemes["equal"] = [1.0 / k] * k
        ss = [max(x, 0.01) for x in s]
        schemes["sharpe"] = clip_norm([x / sum(ss) for x in ss])
        # 质量优先：按 fitness 加权（不看过相关性），再除以平均相关性做去同质化
        fits = [max(((m.get("is") or {}).get("fitness") or 0.05), 0.05) for m in members[-k:]]
        avg_corr = [(sum(C[i]) - 1.0) / max(k - 1, 1) for i in range(k)]
        qual = [f / max(1e-6, (1.0 + max(0.0, avg_corr[i]))) for i, f in enumerate(fits)]
        schemes["quality"] = clip_norm([x / sum(qual) for x in qual])
        try:
            inv = mat_inv([[C[i][j] for j in range(k)] for i in range(k)])
            raw = mat_vec(inv, s)
            raw = [max(x, 0.001) for x in raw]
            schemes["tangency"] = clip_norm([x / sum(raw) for x in raw])
        except Exception as e:
            print(f"  切点组合求解失败：{e}")
            schemes["tangency"] = schemes["equal"]
        schemes["blend"] = [(p + q) / 2 for p, q in zip(schemes["tangency"], schemes["equal"])]
        schemes["blend"] = clip_norm(schemes["blend"])
        schemes["quality"] = [(p + q) / 2 for p, q in zip(schemes["quality"], schemes["equal"])]
        schemes["quality"] = clip_norm(schemes["quality"])

        print("\n  各方案样本内组合夏普：")
        for name, w in schemes.items():
            print(f"    {name:<9}{stats(rows, w)[0]:>7.2f}")

        w = schemes[a.scheme]
        print(f"\n  采用 {a.scheme} 权重（点数按 1,000 取整，合计 100,000）：")
        pts = [int(round(x * TOTAL_POINTS / 1000) * 1000) for x in w]
        pts[-1] += TOTAL_POINTS - sum(pts)
        for i, aid in enumerate(ids):
            print(f"    {aid:<10} {pts[i]:>8,} 点  (权重 {w[i]*100:>5.1f}%)")
        writes += list(zip(ids, pts))

    if not writes:
        print("\n没有可写入的权重")
        return 0

    if not a.apply:
        print("\n（--apply 才写入）")
        return 0

    print("\n写入 ...")
    ok = fail = 0
    for aid, p in writes:
        r = c._request("PATCH", f"{API}/alphas/{aid}", json={"osmosisPoints": p})
        if r.status_code in (200, 204):
            ok += 1
        else:
            fail += 1
            print(f"  ✗ {aid} -> {r.status_code} {r.text[:120]}")
        time.sleep(0.2)
    print(f"写入完成：成功 {ok}，失败 {fail}")

    r = c.get(f"{API}/users/self/consultant/summary")
    if r.status_code == 200:
        print("\n=== 复核 ===")
        for sc in r.json().get("osmosis", []):
            if (sc.get("pointsAllocated") or 0) > 0:
                flag = "✅" if sc["pointsAllocated"] == TOTAL_POINTS else "⚠️"
                print(f"  {flag} {sc['region']}/D{sc['delay']}: {sc['alphas']} 条 / "
                      f"{sc['pointsAllocated']:,} 点")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
