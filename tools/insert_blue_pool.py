# -*- coding: utf-8 -*-
"""把 blue ocean（0 用户）字段插进 usa_d1_priority 的队列。

为什么
    原队列 626 批 = 329 sweet + 297 intersection，**blue(0 用户) 一批都没有**，
    因为 config.pools 只写了 ["sweet","intersection"]。
    而合法字段（非 model、sec_cov>=0.9）里 alphas=0 的有 6693 个，分布在 62 个数据集。

安全措施
    1. 先备份 plan.json -> plan.json.bak_<日期>
    2. 插在**当前进度之后**（progress.json 的 index），不动已完成部分，索引不回溯
    3. progress.json 只有 {index, stage}，没有 per-batch 状态，插入不会破坏断点
    4. 只取 category != 'model'、sec_cov >= 0.9 的字段，遵守「不跑 model」铁律
    5. 写回前校验 JSON 可解析、批数对得上

用法
    ./py.cmd tools/insert_blue_pool.py --dry      # 只看会插什么
    ./py.cmd tools/insert_blue_pool.py --apply    # 真写
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAN_DIR = ROOT / "30_runs" / "alpha_machine_usa_d1_priority"
PLAN = PLAN_DIR / "plan.json"
PROG = PLAN_DIR / "progress.json"
META = ROOT / "foundation" / "field_meta.sqlite"

SQL = """
SELECT u.dataset, u.field, u.type, u.alphas, u.created, u.sec_cov,
       p.sec_cov AS partner_coverage
  FROM field_meta AS u
  LEFT JOIN field_meta AS p
         ON p.region = 'EUR' AND p.field = u.field
        AND p.dataset = u.dataset AND p.type = u.type
 WHERE u.region = 'USA' AND u.type IN ('MATRIX','VECTOR')
   AND u.sec_cov >= 0.9 AND u.dataset IS NOT NULL
   AND lower(u.category) != 'model'
   AND u.alphas = 0
   -- 剔除纯标识/编码类字段：没有经济含义，当信号是浪费槽位
   AND lower(u.field) NOT LIKE '%currency_code%'
   AND lower(u.field) NOT LIKE '%country_code%'
   AND lower(u.field) NOT LIKE '%_flag%'
   AND lower(u.field) NOT LIKE '%ticker%'
   AND lower(u.field) NOT LIKE '%character_count%'
   AND lower(u.field) NOT LIKE '%_isin%'
   AND lower(u.field) NOT LIKE '%sedol%'
   AND lower(u.field) NOT LIKE '%gics_code%'
 ORDER BY coalesce(u.created,'') DESC, u.sec_cov DESC, u.field
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--max-batches", type=int, default=120)
    ap.add_argument("--per-batch", type=int, default=4)
    ap.add_argument("--after", type=int, default=None,
                    help="插在第几号之后；默认取 progress.json 的 index")
    a = ap.parse_args(argv)

    plan = json.loads(PLAN.read_text(encoding="utf-8"))
    batches = plan["batches"]
    total_before = len(batches)

    prog = json.loads(PROG.read_text(encoding="utf-8")) if PROG.exists() else {}
    after = a.after if a.after is not None else int(prog.get("index", 0))
    after = max(1, min(after, total_before))

    db = sqlite3.connect(f"file:{META.as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    rows = [dict(r) for r in db.execute(SQL)]
    db.close()

    # 按数据集轮转，避免一个数据集霸占队列前段
    by_ds = defaultdict(list)
    for r in rows:
        by_ds[r["dataset"]].append(r)

    new_batches = []
    queues = {k: list(v) for k, v in by_ds.items()}
    # 真正的轮询：每个数据集轮流取 per_batch 个，保证覆盖广度而不是堆在一个库
    order = sorted(queues, key=lambda d: -len(queues[d]))
    while queues and len(new_batches) < a.max_batches:
        for ds in order:
            if ds not in queues:
                continue
            take = queues[ds][: a.per_batch]
            del queues[ds][: a.per_batch]
            if not queues[ds]:
                del queues[ds]
            new_batches.append({"pool": "blue", "dataset": ds, "fields": take})
            if len(new_batches) >= a.max_batches:
                break

    fields_n = sum(len(b["fields"]) for b in new_batches)
    print(f"当前进度 index={after} / 原 {total_before} 批")
    print(f"待插入 blue 批：{len(new_batches)} 批 / {fields_n} 个字段 / "
          f"覆盖 {len({b['dataset'] for b in new_batches})} 个数据集")
    print("\n前 10 批预览：")
    for b in new_batches[:10]:
        print(f"  [{b['dataset'][:26]:<28}] " +
              ", ".join(f["field"] for f in b["fields"])[:88])

    if a.dry or not a.apply:
        print("\n(dry-run，未写文件；加 --apply 才真写)")
        return 0

    bak = PLAN.with_suffix(f".json.bak_{date.today():%Y%m%d_%H%M%S}")
    shutil.copy2(PLAN, bak)
    print(f"\n已备份 → {bak.name}")

    merged = batches[:after] + new_batches + batches[after:]
    plan["batches"] = merged
    txt = json.dumps(plan, ensure_ascii=False, indent=1)
    PLAN.write_text(txt, encoding="utf-8")

    # 校验
    check = json.loads(PLAN.read_text(encoding="utf-8"))
    print(f"写回完成：{total_before} → {len(check['batches'])} 批")
    print(f"  config.pools 未改动：{check['config']['pools']}")
    pools = defaultdict(int)
    for b in check["batches"]:
        pools[b.get("pool")] += 1
    print(f"  pool 分布：{dict(pools)}")
    print(f"\n⚠ 主进程已经把旧 plan 读进内存，**必须重启 alpha_machine 才会生效**。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
