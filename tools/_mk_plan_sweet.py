# -*- coding: utf-8 -*-
"""生成 usa_d1_sweet 计划：甜点区优先，蓝海交给免费队列。

用户 2026-11-26 口径
    「先优先跑那种不撞车且最新的字段、有人跑出阿尔法但不多的（阿尔法不是 0 的）甜点区，
      等配额用完再去跑蓝海的 0 阿尔法。」

与 usa_d1_ra 的区别
    ① 四层撞车剔除（字段黑名单 / 库黑名单 / 库 PC 撞死 / 撞车地图判死）；
    ② **alphas=0 全部踢出**——它们走 foundation/free_fields_*.json 的免费队列，
       不该占付费 plan 的槽位（回测器 _free_only 在配额用完时自动切过去）；
    ③ 一阶已跑完（traversed_index 里 exprs >= 5）的字段踢出，不重复烧；
    ④ 排序：甜点区 3~50 最前，其次 >50，最后 1~2（信号未证实）。

分层依据（alphas 是双峰分布）
    3~50   ：有产出证明、又不至于太拥挤  → 最优
    >50    ：信号强但极拥挤，PC 风险高    → 第二
    1~2    ：产出少，信号未证实          → 第三
层内顺序：created 最新 → users 最少 → sec_cov 最高，并按数据集轮转防霸屏。
"""
from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
import pool_rules as pr  # noqa: E402

DB = ROOT / "foundation" / "field_meta.sqlite"
SRC_PLAN = ROOT / "30_runs" / "smart_usa_d1_ra" / "plan.json"
OUT_DIR = ROOT / "30_runs" / "smart_usa_d1_sweet"
OTHERS = ("EUR", "ASI", "GLB", "AMR", "CHN", "HKG", "KOR")
ONE_SHOT_EXPRS = 5      # traversed_index 里 exprs >= 5 视为一阶 5 形态已跑完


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
        out.append({"dataset": ds, "field": field, "type": ftype,
                    "alphas": alphas or 0, "users": users or 0,
                    "created": created or "", "sec_cov": cov or 0,
                    "regions": sorted(set(regions.split(","))) if regions else []})
    return out


def exprs_map():
    """traversed_index.tsv 里每个字段试过的表达式数（取各组合的最大值）。"""
    path = ROOT / "foundation" / "traversed_index.tsv"
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        p = line.split("\t")
        if len(p) > 8 and (p[1] or "USA") == "USA":
            try:
                n = int(p[6] or 0)
            except ValueError:
                n = 0
            out[p[5]] = max(out.get(p[5], 0), n)
    return out


def tier(f):
    """第 1 层 = alphas 1~50（用户口径「有人跑出阿尔法但不多」）。

    2026-11-26 实测：若把 3~50 单独作为甜点区，只有 104 个字段且**全部落在 analyst15 一个库**，
    等于整批只验证一个库。合并 1~50 后有 302 个、覆盖 17 个库，才看得出哪个库活。
    """
    a = f["alphas"]
    if 1 <= a <= 50:
        return 0
    if a <= 200:
        return 1
    return 2


def inner_key(f):
    # created 倒序（最新在前）：把字符串转成可比较的负序
    c = f["created"] or ""
    return (tuple(-ord(ch) for ch in c), f["users"], -f["sec_cov"], f["field"])


def round_robin(fields):
    """按数据集轮转，每轮先取「剩余字段最少」的库。

    为什么不是按库名字母序：analyst15 一个库就有 1023 个字段（占全 plan 68%），
    按字母序排会让它从第 1 名一直霸到第 1000 名，前几百次模拟只验证了一个库。
    改成小库优先后，前 300 个位置能覆盖 17 个库，先看清哪个库有信号。
    """
    by_ds = defaultdict(list)
    for f in sorted(fields, key=inner_key):
        by_ds[f["dataset"]].append(f)
    out = []
    while by_ds:
        for ds in sorted(by_ds, key=lambda d: (len(by_ds[d]), d)):
            out.append(by_ds[ds].pop(0))
            if not by_ds[ds]:
                del by_ds[ds]
    return out


def main():
    rows = load()
    black = pr._read_list(ROOT / "foundation" / "blacklist.txt")
    ds_black = pr.dataset_blacklist(ROOT)
    pc_black = pr.pc_blacklist(ROOT)
    dead = pr.traversed_dead_fields(ROOT)
    exprs = exprs_map()

    drop = Counter()
    kept = []
    for f in rows:
        reason = pr.reject_reason(f, blacklist=black, ds_black=ds_black,
                                  pc_black=pc_black, traversed_dead=dead)
        if reason:
            drop[reason] += 1
            continue
        if exprs.get(f["field"], 0) >= ONE_SHOT_EXPRS:
            drop["FIRST_DONE"] += 1
            continue
        if f["alphas"] == 0:
            drop["FREE_POOL"] += 1          # 走 foundation/free_fields_*.json
            continue
        kept.append(f)

    tiers = defaultdict(list)
    for f in kept:
        tiers[tier(f)].append(f)
    planned = []
    for t in sorted(tiers):
        planned.extend(round_robin(tiers[t]))
    for i, f in enumerate(planned, 1):
        f["source"] = f"sweet#{i:04d}"

    src = json.loads(SRC_PLAN.read_text(encoding="utf-8"))
    # settings 从旧 plan 继承，但强制 FULL（2026-11-26 用户决定「以后都跑 FULL」：
    # maxTrade=ON 在 QUICK 下不生效，QUICK 和 FULL 的差距不是噪音）。
    settings = {**(src.get("settings") or {}), "simulationMode": "FULL"}
    dataset_fields = defaultdict(list)
    for f in rows:
        dataset_fields[f["dataset"]].append({
            "dataset": f["dataset"], "field": f["field"], "type": f["type"],
            "alphas": f["alphas"], "users": f["users"]})

    plan = {
        "name": "usa_d1_sweet",
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
        "from_plan": "sweet_2region",
        "free_pool": True,          # 配额用完后自动切蓝海队列
        "dataset_fields": dict(dataset_fields),
        "allow_model_like": False,
        "band": [0.15, 0.30],
        "theme_weight": 0.5,
        "settings": settings,
        "fields": planned,
        "excluded": dict(drop),
        "traversed_dead": len(dead),
        "daily_cap": 4200,
        "arm_priors": {},
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1),
                                       encoding="utf-8")

    print(f"写出 {OUT_DIR / 'plan.json'}")
    print(f"2 区交集 {len(rows)} → 保留 {len(planned)}｜数据集 {len(dataset_fields)}")
    print(f"剔除：{dict(drop)}")
    for t, lab in [(0, "3~50 甜点区"), (1, ">50 拥挤"), (2, "1~2 弱")]:
        print(f"  第{t+1}层 {lab}: {len(tiers[t])}")
    print()
    print(f"{'#':>3} {'field':42s} {'dataset':18s} {'a':>4} {'u':>4} {'created':10s}")
    for i, f in enumerate(planned[:30], 1):
        print(f"{i:3d} {f['field'][:42]:42s} {f['dataset'][:18]:18s} "
              f"{f['alphas']:4d} {f['users']:4d} {f['created']:10s}")


if __name__ == "__main__":
    main()
