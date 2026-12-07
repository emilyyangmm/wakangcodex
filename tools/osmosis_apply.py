# -*- coding: utf-8 -*-
"""Osmosis 点数分配：读快照 → 计划 → 写入 → 复核。

平台机制（从 `_wq_index.js` 前端 bundle 反查确认）：
    分配点数是 `PATCH /alphas/{id}`，body 里带 `osmosisPoints`。
    前端对它做了专门的 400 错误映射（`errorosmosisPoints`），说明该字段可写。

安全设计
    --dry-run（默认）只打印计划，不写
    --apply      才真的 PATCH
    --noop-test  用「当前值」写一条，验证接口接受该字段（等价一次无操作）
    每次写入前把旧值存进 30_runs/_osmosis_before.json，可人工回滚

用法
    python tools/osmosis_apply.py --plan glb,usa        # 看计划
    python tools/osmosis_apply.py --noop-test           # 接口可用性测试
    python tools/osmosis_apply.py --plan glb,usa --apply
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
SNAP = ROOT / "30_runs" / "_osmosis_before.json"


def load_active(c: BrainClient) -> list[dict]:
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
    return rows


def key_of(x: dict):
    st = x.get("settings") or {}
    return (st.get("region"), st.get("delay"))


def plan_scope(members: list[dict], spares: list[dict], replace_n: int, points: int,
               weight: str = "fitness", floor: int = 4000, cap: int = 20000):
    """把最弱的 replace_n 条换成最强的备胎。

    weight="equal"   → 每条等权（points 固定）
    weight="fitness" → 按 fitness 加权，设下限 floor / 上限 cap，总和归一化到 100,000
    """
    weak = sorted(members, key=lambda x: ((x.get("is") or {}).get("fitness") or 0))[:replace_n]
    weak_ids = {x["id"] for x in weak}
    keep = [x for x in members if x["id"] not in weak_ids]
    add = sorted(spares, key=lambda x: -((x.get("is") or {}).get("fitness") or 0))[:replace_n]
    final = keep + add

    if weight == "equal":
        return weak, add, [(x, points) for x in final]

    # 按 fitness 加权 + 上下限 + 归一化到 100,000
    fits = [max(((x.get("is") or {}).get("fitness") or 0.01), 0.01) for x in final]
    raw = [f / sum(fits) * 100000 for f in fits]
    adj = [min(max(r, floor), cap) for r in raw]
    # 迭代把差额摊到未触顶的项上
    for _ in range(8):
        diff = 100000 - sum(adj)
        if diff == 0:
            break
        free = [i for i, v in enumerate(adj) if (v > floor if diff < 0 else v < cap)]
        if not free:
            break
        share = diff / len(free)
        for i in free:
            adj[i] = min(max(adj[i] + share, floor), cap)
    adj = [int(round(v / 1000) * 1000) for v in adj]
    adj[-1] += 100000 - sum(adj)      # 抹平取整误差
    return weak, add, list(zip(final, adj))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default="glb,usa", help="要重排的 scope，逗号分隔：glb,usa")
    ap.add_argument("--replace", type=int, default=None, help="每个 scope 换几条（默认 GLB 5 / 其它 3）")
    ap.add_argument("--points", type=int, default=10000, help="equal 权重时每条点数")
    ap.add_argument("--weight", default="fitness", choices=["fitness", "equal"])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--noop-test", action="store_true")
    a = ap.parse_args(argv)

    c = BrainClient(); c.login()
    rows = load_active(c)
    print(f"ACTIVE {len(rows)} 条")

    # 快照
    snap = {x["id"]: {"points": x.get("osmosisPoints") or 0, "key": key_of(x)}
            for x in rows}
    if a.apply:
        SNAP.write_text(json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已快照旧分配 -> {SNAP.relative_to(ROOT)}")

    # 接口可用性测试：用当前值写一条（等价无操作）
    if a.noop_test:
        target = next((x for x in rows if (x.get("osmosisPoints") or 0) > 0), None)
        if not target:
            print("没有已分配的 alpha 可测")
            return 1
        cur = target["osmosisPoints"]
        r = c._request("PATCH", f"{API}/alphas/{target['id']}",
                       json={"osmosisPoints": cur})
        print(f"noop PATCH {target['id']} osmosisPoints={cur} -> HTTP {r.status_code} {r.text[:200]}")
        return 0

    wanted = {s.strip().lower() for s in a.plan.split(",") if s.strip()}
    by_key = {}
    for x in rows:
        by_key.setdefault(key_of(x), []).append(x)

    total_plan = []
    for (reg, dl), items in sorted(by_key.items(), key=lambda kv: str(kv[0])):
        if reg is None or reg.lower() not in wanted:
            continue
        members = [x for x in items if (x.get("osmosisPoints") or 0) > 0]
        spares = [x for x in items if (x.get("osmosisPoints") or 0) == 0]
        n = a.replace if a.replace is not None else (5 if reg.upper() == "GLB" else 3)
        n = min(n, len(members), len(spares))
        if n == 0:
            print(f"\n=== {reg}/D{dl}: 没有备胎可换，跳过 ===")
            continue
        weak, add, final = plan_scope(members, spares, n, a.points, weight=a.weight)
        print(f"\n=== {reg}/D{dl}  换 {n} 条，权重={a.weight} ===")
        print("  换出：")
        for x in weak:
            f = (x.get("is") or {}).get("fitness")
            print(f"    - {x['id']:<10} fitness {f:.2f}  原 {x.get('osmosisPoints'):,} 点")
        print("  换进：")
        for x in add:
            f = (x.get("is") or {}).get("fitness")
            print(f"    + {x['id']:<10} fitness {f:.2f}")
        print(f"  新组合 {len(final)} 条，合计 {sum(p for _, p in final):,} 点：")
        for x, p in sorted(final, key=lambda t: -t[1]):
            f = (x.get("is") or {}).get("fitness")
            print(f"      {x['id']:<10} fitness {f:>5.2f}  →  {p:,} 点")
        total_plan += final

    if not total_plan:
        print("\n没有可执行的计划")
        return 0

    if not a.apply:
        print("\n（--apply 才会真的写入；以上为 dry-run）")
        return 0

    print("\n开始写入 ...")
    ok, fail = 0, 0
    # 先把被换出的清零，避免写入过程中 scope 总点数超过 100,000
    removed = set()
    for (reg, dl), items in by_key.items():
        if reg is None or reg.lower() not in wanted:
            continue
        members = [x for x in items if (x.get("osmosisPoints") or 0) > 0]
        spares = [x for x in items if (x.get("osmosisPoints") or 0) == 0]
        n = a.replace if a.replace is not None else (5 if reg.upper() == "GLB" else 3)
        n = min(n, len(members), len(spares))
        if n == 0:
            continue
        weak, _, _ = plan_scope(members, spares, n, a.points, weight=a.weight)
        for x in weak:
            removed.add(x["id"])
    for aid in removed:
        r = c._request("PATCH", f"{API}/alphas/{aid}", json={"osmosisPoints": 0})
        if r.status_code in (200, 204):
            print(f"  · 清零 {aid}")
        else:
            print(f"  ✗ 清零 {aid} -> {r.status_code} {r.text[:120]}")
        time.sleep(0.2)

    for x, pts in total_plan:
        r = c._request("PATCH", f"{API}/alphas/{x['id']}", json={"osmosisPoints": pts})
        if r.status_code in (200, 204):
            ok += 1
        else:
            fail += 1
            print(f"  ✗ {x['id']} -> {r.status_code} {r.text[:160]}")
        time.sleep(0.25)
    print(f"写入完成：成功 {ok}，失败 {fail}")

    # 复核
    r = c.get(f"{API}/users/self/consultant/summary")
    if r.status_code == 200:
        print("\n复核 scope：")
        for s in r.json().get("osmosis", []):
            if (s.get("pointsAllocated") or 0) > 0:
                print(f"  {s['region']}/D{s['delay']}: {s.get('alphas')} 条 / "
                      f"{s['pointsAllocated']:,} 点")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
