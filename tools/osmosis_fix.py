# -*- coding: utf-8 -*-
"""修复 Osmosis 分配：把 GLB / USA 两个 scope 调回「10 条 / 整 100,000 点」。

背景（2026-11-13 实做时踩到的两个平台约束）：
    1. `osmosisPoints` 最小是 1，**不能设 0** ⇒ 想"踢出"一条只能试 null 或给 1 点。
    2. 非补偿 alpha 不能分配：`Cannot update Osmosis points for non-compensated alpha.`
       （`P0wmoneK` 就是这种，必须换人。）

用法
    python tools/osmosis_fix.py            # 只打印现状与计划
    python tools/osmosis_fix.py --apply
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"

# 目标组合（按 fitness 排序后的最终成员）
TARGET = {
    ("GLB", 1): ["A1VvR5Re", "GrWV0An0", "Vk6m0Nrb", "QP38mqew", "wpjjMWXp",
                 "bl6PMno6", "pwPMoNjV", "leAvWbQA", "mLoOARK1", "QP732PMr"],
    ("USA", 1): ["wp9a2rZ1", "LL5poX0L", "ZYmlY66j", "np7WYgRa", "9qWlgoEx",
                 "pwR6x5xg", "E5Vb8EGm", "e79jOaEE", "rK5ePajo", "A1ldMNEw"],
    ("IND", 1): ["ZYmNKo81", "omEKqnAn", "MP02L81n", "pwvpwnPq", "j2ea507j",
                 "bl8rEAV6", "QPvl9Ovp", "d5KZpadY", "d5Wpl5mJ", "2rjX8wRP"],
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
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
    by_id = {x["id"]: x for x in rows}

    # 期望点数：按 fitness 加权，下限 4000 / 上限 20000，归一化到 100,000
    def weights(ids):
        fits = [(i, max(((by_id[i].get("is") or {}).get("fitness") or 0.01), 0.01)) for i in ids]
        raw = [f / sum(f for _, f in fits) * 100000 for _, f in fits]
        adj = [min(max(v, 4000), 20000) for v in raw]
        for _ in range(8):
            diff = 100000 - sum(adj)
            if diff == 0:
                break
            free = [k for k, v in enumerate(adj) if (v > 4000 if diff < 0 else v < 20000)]
            if not free:
                break
            for k in free:
                adj[k] = min(max(adj[k] + diff / len(free), 4000), 20000)
        out = [int(round(v / 1000) * 1000) for v in adj]
        out[-1] += 100000 - sum(out)
        return list(zip(ids, out))

    plan = {}
    for key, ids in TARGET.items():
        missing = [i for i in ids if i not in by_id]
        if missing:
            print(f"⚠️ {key} 里这些 id 不在 ACTIVE 列表：{missing}")
            continue
        plan[key] = weights(ids)

    # 现状
    print("=== 当前分配 ===")
    cur = {}
    for x in rows:
        st = x.get("settings") or {}
        k = (st.get("region"), st.get("delay"))
        if (x.get("osmosisPoints") or 0) > 0:
            cur.setdefault(k, []).append(x["id"])
    for k in sorted(cur, key=str):
        print(f"  {k}: {len(cur[k])} 条")

    # 需要腾出的（同 scope 内、有分数、但不在目标里）
    to_clear = {}
    for key, ids in TARGET.items():
        for aid in cur.get(key, []):
            if aid not in ids:
                to_clear.setdefault(key, []).append(aid)

    print("\n=== 计划 ===")
    for key, pairs in plan.items():
        print(f"  {key}: {len(pairs)} 条，合计 {sum(p for _, p in pairs):,} 点")
        for aid, p in pairs:
            fit = (by_id[aid].get("is") or {}).get("fitness")
            print(f"      {aid:<10} fit {fit:>5.2f} → {p:,}")
        if to_clear.get(key):
            print(f"    需腾出：{to_clear[key]}")

    if not a.apply:
        print("\n（--apply 才写入）")
        return 0

    print("\n写入 ...")
    # 1) 先腾出：试 null，失败则给最小 1 点；记录残余点数
    leftover = 0
    for key, aids in to_clear.items():
        for aid in aids:
            r = c._request("PATCH", f"{API}/alphas/{aid}", json={"osmosisPoints": None})
            remain = 0
            if r.status_code not in (200, 204):
                r = c._request("PATCH", f"{API}/alphas/{aid}", json={"osmosisPoints": 1})
                remain = 1
            leftover += remain
            print(f"  腾出 {aid}: HTTP {r.status_code}，残余 {remain} 点")
            time.sleep(0.2)
    print(f"腾出后残余合计 {leftover} 点；目标组合需合计 {100000 - leftover:,} 点")

    # 2) 再写目标（总额按残余扣减）
    ok = fail = 0
    for key, pairs in plan.items():
        ids = [aid for aid, _ in pairs]
        target_total = 100000 - leftover
        fits = [(i, max(((by_id[i].get("is") or {}).get("fitness") or 0.01), 0.01)) for i in ids]
        raw = [f / sum(f for _, f in fits) * target_total for _, f in fits]
        adj = [min(max(v, 4000), 20000) for v in raw]
        for _ in range(8):
            diff = target_total - sum(adj)
            if diff == 0:
                break
            free = [k for k, v in enumerate(adj) if (v > 4000 if diff < 0 else v < 20000)]
            if not free:
                break
            for k in free:
                adj[k] = min(max(adj[k] + diff / len(free), 4000), 20000)
        pts = [int(round(v / 1000) * 1000) for v in adj]
        pts[-1] += target_total - sum(pts)
        for aid, p in zip(ids, pts):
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
        for s in r.json().get("osmosis", []):
            if (s.get("pointsAllocated") or 0) > 0:
                ok_flag = "✅" if s["pointsAllocated"] == 100000 and s["alphas"] >= 10 else "⚠️"
                print(f"  {ok_flag} {s['region']}/D{s['delay']}: {s['alphas']} 条 / {s['pointsAllocated']:,} 点")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
