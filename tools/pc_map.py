# -*- coding: utf-8 -*-
"""PC 地图：用已 ACTIVE 的 alpha 反查「哪个数据集在生产池里已经拥挤」。

为什么这么做
    PC（PROD_CORRELATION）是**跟全平台生产池比**，我们无法直接测某个字段的 PC ——
    只能等模拟出来。但已提交的 alpha 身上带着当时算出的 PC。
    把它们的 PC 按「所用字段所属数据集」聚合，就得到一张经验性的拥挤地图：
        PC 高的数据集 ⇒ 别再往里投，投了也是撞墙
        PC 低的数据集 ⇒ 还有空间

用法
    python tools/pc_map.py --limit 40 --region USA
    python tools/pc_map.py --limit 40            # 全部地区
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

CACHE = ROOT / "30_runs" / "_pc_map_cache.json"


def fields_of(code: str, region: str, con) -> set[str]:
    out = set()
    for ident in re.findall(r"[a-z_][a-z0-9_]*", code):
        row = con.execute("SELECT ds FROM fields WHERE region=? AND field=?",
                          (region, ident)).fetchone()
        if row:
            out.add(row[0])
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--region", default=None, help="只统计某地区（默认全部）")
    ap.add_argument("--refresh", action="store_true", help="忽略缓存重新拉")
    a = ap.parse_args(argv)

    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    con = sqlite3.connect(ROOT / "foundation" / "fields.sqlite")

    c = BrainClient(); c.login()
    ids, off = [], 0
    while len(ids) < a.limit:
        r = c.get("https://api.worldquantbrain.com/users/self/alphas",
                  params={"limit": 50, "offset": off, "status": "ACTIVE"})
        if r.status_code != 200:
            break
        page = r.json().get("results", [])
        if not page:
            break
        ids += [x["id"] for x in page]
        off += 50
        if len(page) < 50:
            break
    ids = ids[: a.limit]

    rows = []
    for i, aid in enumerate(ids, 1):
        if aid in cache and not a.refresh:
            rows.append(cache[aid]); continue
        try:
            d = c.get_alpha_details(aid)
        except Exception as e:
            print(f"  {aid} 失败 {type(e).__name__}"); continue
        is_ = d.get("is") or {}
        st = d.get("settings") or {}
        checks = {x.get("name"): x for x in (is_.get("checks") or [])}
        pc = (checks.get("PROD_CORRELATION") or {}).get("value")
        sc = (checks.get("SELF_CORRELATION") or {}).get("value")
        code = (d.get("regular") or {}).get("code") or ""
        reg = st.get("region") or "USA"
        rec = {"aid": aid, "region": reg, "pc": pc, "sc": sc,
               "sharpe": is_.get("sharpe"), "turnover": is_.get("turnover"),
               "datasets": sorted(fields_of(code, reg, con)), "code": code[:120]}
        cache[aid] = rec
        rows.append(rec)
        if i % 10 == 0:
            print(f"  {i}/{len(ids)} ...")
        time.sleep(0.3)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")

    if a.region:
        rows = [r for r in rows if r["region"] == a.region]

    # ── 按数据集聚合 ────────────────────────────────────────────
    agg = defaultdict(list)
    for r in rows:
        if r["pc"] is None:
            continue
        for ds in r["datasets"]:
            agg[ds].append(r["pc"])

    print(f"\n有效样本：{sum(1 for r in rows if r['pc'] is not None)} / {len(rows)} 条有 PC 读数")
    print(f"\n{'dataset':<30}{'n':>4}{'PC中位':>8}{'PC最高':>8}  拥挤判断")
    for ds, v in sorted(agg.items(), key=lambda kv: -len(kv[1])):
        v = sorted(v)
        med = v[len(v) // 2]
        flag = "🔴 已拥挤" if med >= 0.7 else ("⚠️ 接近线" if med >= 0.6 else "✅ 有空间")
        print(f"{ds:<30}{len(v):>4}{med:>8.3f}{max(v):>8.3f}  {flag}")

    print("\n口径提醒：PC 是提交当时相对生产池的值，会随时间变化；"
          "样本 n 小的数据集只能作参考。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
