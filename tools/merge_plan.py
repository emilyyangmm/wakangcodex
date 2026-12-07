# -*- coding: utf-8 -*-
"""把一批字段安全地并入一个已存在的 plan.json（回测器停止时用）。

为什么不直接用 add_fields 指令
    add_fields 走 ai/directives.jsonl，只在【进程运行时】由 _apply_directive 处理，
    而且要等下一轮循环。计划已经跑完（cursor == len(fields)）时，进程会直接退出，
    指令根本没机会生效。停机时改 plan.json 是最直接的。
    另外 add_fields 只按字段名去重，不检查 dataset，跨数据集同名会误判。

安全措施
    ① 先备份 plan.json（带时间戳）
    ② 按 (dataset, field) 去重，已在计划里的不重复加
    ③ 与 dataset_fields 快照合并（配对查找要用同一个数据集的完整字段池）
    ④ 只追加，不动已有字段顺序，所以 cursor 不需要调整
    ⑤ --dry-run 先看结果

用法
    python tools/merge_plan.py --name usa_d1_sweet --from 30_runs/_pair_fields_usa.json --dry-run
    python tools/merge_plan.py --name usa_d1_sweet --from 30_runs/_pair_fields_usa.json
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from pool_rules import dataset_blacklist, traversed_dead_fields  # noqa: E402


def _read_set(path: Path) -> set:
    if not path.exists():
        return set()
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line:
            out.add(line.split()[0])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True, help="计划名（不带 smart_ 前缀），如 usa_d1_sweet")
    ap.add_argument("--from", dest="src", required=True, help="字段 JSON：{'fields': [...]} 或裸列表")
    ap.add_argument("--source", default="supplement", help="写进 plan 的 source 标签")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    run_dir = ROOT / "30_runs" / f"smart_{a.name}"
    plan_path = run_dir / "plan.json"
    if not plan_path.exists():
        print(f"找不到 {plan_path}")
        return 2
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    src = json.loads((ROOT / a.src if not Path(a.src).is_absolute() else Path(a.src))
                     .read_text(encoding="utf-8"))
    incoming = src.get("fields") if isinstance(src, dict) else src
    if not incoming:
        print("来源文件里没有 fields")
        return 2

    fields = plan["fields"]
    have = {(f["dataset"], f["field"]) for f in fields}

    # 撞车层：与 build_plan 的 admit() 同源。
    # 2026-11-28 查明：本脚本原来只按 (dataset, field) 去重，完全不过撞车层，
    # 导致 supplement 追加的 1130 个字段里 540 个（47.8%）落在已判死的库，
    # bulk1 追加的 5832 个里 1260 个（21.6%）同样。
    #
    # 注意：这里**没有 PC_BLACK**。PC 是「这条 alpha 的 PnL vs 全平台生产池」的
    # 表达式级指标，同一个库里价值字段和动量字段的 PC 能差 0.5 以上，用库级中位数
    # 封库会误杀（用户 2026-11-28 纠正）。库级只能当先验提示，不能当禁令。
    ds_black = dataset_blacklist(ROOT)
    dead = traversed_dead_fields(ROOT)
    field_black = _read_set(ROOT / "foundation" / "blacklist.txt")
    dropped = Counter()

    add, skipped = [], 0
    for row in incoming:
        key = (row.get("dataset"), row.get("field"))
        if not key[0] or not key[1]:
            continue
        if key in have:
            skipped += 1
            continue
        if row["field"] in field_black:
            dropped["FIELD_BLACK"] += 1
            continue
        if row["dataset"] in ds_black:
            dropped["DATASET_BLACK"] += 1
            continue
        if row["field"] in dead:
            dropped["TRAVERSED_DEAD"] += 1
            continue
        have.add(key)
        add.append({
            "dataset": row["dataset"], "field": row["field"],
            "type": row.get("type") or "MATRIX",
            "alphas": row.get("alphas"), "users": row.get("users"),
            "sec_cov": row.get("cov") or row.get("sec_cov"),
            "source": f"{a.source}#{len(add) + 1:04d}",
        })

    # dataset_fields 快照同步补齐：配对查找与加腿都依赖它
    ds_fields = plan.setdefault("dataset_fields", {})
    ds_added = defaultdict(int)
    for row in add:
        bucket = ds_fields.setdefault(row["dataset"], [])
        names = {x.get("field") for x in bucket}
        if row["field"] not in names:
            bucket.append({"dataset": row["dataset"], "field": row["field"],
                           "type": row["type"], "alphas": row["alphas"],
                           "users": row["users"]})
            ds_added[row["dataset"]] += 1

    print(f"计划现有 {len(fields)} 个字段；来源 {len(incoming)} 个")
    print(f"  新增 {len(add)}，跳过重复 {skipped}")
    if dropped:
        print(f"  撞车层剔除 {sum(dropped.values())}：{dict(dropped)}")
    print(f"  dataset_fields 快照补齐：{dict(ds_added)}")
    print(f"  新 cursor 起点不变（cursor={plan.get('cursor')} / {len(fields)}），追加后总长 {len(fields) + len(add)}")
    for row in add[:10]:
        print(f"    + {row['dataset']:24s} {row['field'][:44]:44s} a={row['alphas']}")
    if len(add) > 10:
        print(f"    ... 另外 {len(add) - 10} 个")

    if a.dry_run:
        print("\n(dry-run，未写文件)")
        return 0
    if not add:
        print("没有新字段，不写文件")
        return 0

    backup = plan_path.with_suffix(f".json.bak_{time.strftime('%Y%m%d_%H%M%S')}")
    shutil.copy2(plan_path, backup)
    plan["fields"].extend(add)
    plan.setdefault("merged", []).append({
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "from": a.src,
        "added": len(add), "skipped": skipped, "source": a.source})
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n已备份 {backup.name}")
    print(f"已写入 {plan_path}：{len(plan['fields'])} 个字段")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
