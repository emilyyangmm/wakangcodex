# -*- coding: utf-8 -*-
"""生成 usa_d1_ra 计划：按「2 区交集 + 甜点区 + 最新 + 蓝海」排序。

与现有 smart_usa_d1_smart 的区别
    现有计划继承 alpha_machine_usa_d1_priority 的批次顺序，只筛 USA、不筛跨区，
    71.5% 的字段做不了 RA。
    本计划只保留「USA + 至少一个其他区」的字段（5,993 个），并按四层排序。

分层依据（alphas 是双峰分布）
    3~50   ：有产出证明、又不至于太拥挤  → 最优，排最前
    >50    ：信号强但极拥挤，PC 风险高    → 第二
    1~2    ：产出少，信号未证实          → 第三
    0      ：没人碰过，可能是没信号        → 最后

层内顺序：created 最新 → users 最少 → sec_cov 最高，并按数据集轮转防霸屏。
"""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "field_meta.sqlite"
SRC_PLAN = ROOT / "30_runs" / "smart_usa_d1_smart" / "plan.json"
OUT_DIR = ROOT / "30_runs" / "smart_usa_d1_ra"
OTHERS = ("EUR", "ASI", "GLB", "AMR", "CHN", "HKG", "KOR")


def load():
    con = sqlite3.connect(DB)
    ph = ",".join("?" * len(OTHERS))
    rows = con.execute(f"""
    SELECT u.field, u.dataset, u.type, u.alphas, u.users, u.created, u.sec_cov,
           group_concat(o.region) AS regions
      FROM field_meta u
      JOIN field_meta o ON o.field = u.field
                       AND o.region IN ({ph}) AND o.sec_cov >= 0.9
     WHERE u.region = 'USA' AND u.sec_cov >= 0.9
       AND u.type IN ('MATRIX','VECTOR')
       AND u.dataset IS NOT NULL
       AND lower(coalesce(u.category,'')) != 'model'
     GROUP BY u.field
    """, OTHERS).fetchall()
    con.close()
    out = []
    for field, ds, ftype, alphas, users, created, cov, regions in rows:
        out.append({
            "dataset": ds, "field": field, "type": ftype,
            "alphas": alphas or 0, "users": users or 0,
            "created": created or "", "sec_cov": cov or 0,
            "regions": sorted(set(regions.split(","))) if regions else [],
        })
    return out


def tier(f):
    a = f["alphas"]
    if 3 <= a <= 50:
        return 0
    if a > 50:
        return 1
    if a > 0:
        return 2
    return 3


def inner_key(f):
    # created 倒序（最新在前）：把字符串转成可比较的负序
    c = f["created"] or ""
    return (tuple(-ord(ch) for ch in c), f["users"], -f["sec_cov"], f["field"])


def round_robin(fields):
    """按数据集轮转，避免单一数据集霸屏。"""
    by_ds = defaultdict(list)
    for f in sorted(fields, key=inner_key):
        by_ds[f["dataset"]].append(f)
    out = []
    while by_ds:
        for ds in list(by_ds):
            out.append(by_ds[ds].pop(0))
            if not by_ds[ds]:
                del by_ds[ds]
    return out


def main():
    rows = load()
    tiers = defaultdict(list)
    for f in rows:
        tiers[tier(f)].append(f)

    planned = []
    for t in sorted(tiers):
        planned.extend(round_robin(tiers[t]))
    # smart_machine.py 启动时会直接打印 f["source"]，缺这个键会 KeyError 退出（实测踩过）。
    for i, f in enumerate(planned, 1):
        f["source"] = f"ra2r#{i:04d}"

    src = json.loads(SRC_PLAN.read_text(encoding="utf-8"))
    settings = dict(src["settings"])

    dataset_fields = defaultdict(list)
    for f in rows:
        dataset_fields[f["dataset"]].append({
            "dataset": f["dataset"], "field": f["field"], "type": f["type"],
            "alphas": f["alphas"], "users": f["users"],
        })

    plan = {
        "name": "usa_d1_ra",
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
        "from_plan": "ra_ranked_2region",
        "free_pool": False,
        "dataset_fields": dict(dataset_fields),
        "allow_model_like": False,
        "band": [0.15, 0.30],
        "theme_weight": 0.5,
        "settings": settings,
        "fields": planned,
        "excluded": {},
        "arm_priors": {},
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"写出 {OUT_DIR / 'plan.json'}")
    print(f"字段 {len(planned)}｜数据集 {len(dataset_fields)}")
    for t, lab in [(0, "3~50 最优"), (1, ">50 拥挤"), (2, "1~2 弱"), (3, "0 空白")]:
        print(f"  第{t+1}层 {lab}: {len(tiers[t])}")
    print()
    print(f"{'#':>3} {'field':42s} {'dataset':18s} {'a':>4} {'u':>4} {'created':10s} 交集")
    for i, f in enumerate(planned[:40], 1):
        print(f"{i:3d} {f['field'][:42]:42s} {f['dataset'][:18]:18s} "
              f"{f['alphas']:4d} {f['users']:4d} {f['created']:10s} {','.join(f['regions'])}")


if __name__ == "__main__":
    main()
