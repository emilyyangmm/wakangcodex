# -*- coding: utf-8 -*-
"""细分：同一表达式 + 同一 simulationMode 出现多个 alpha，才是真重复投递。"""
import json
import os
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

dup_same_mode, dup_cross_mode = [], []
tot = 0
for d in ("30_runs/smart_usa_d1_sweet", "30_runs/smart_usa_d1_ra"):
    p = os.path.join(d, "families.jsonl")
    if not os.path.exists(p):
        continue
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            fam = json.loads(line)
        except ValueError:
            continue
        key = defaultdict(set)          # (expr, mode) -> alphas
        for row in fam.get("full_rows") or []:
            e = (row.get("expr") or "").strip()
            a = row.get("alpha")
            mode = ((row.get("settings") or {}).get("simulationMode") or "?")
            if e and a:
                key[(e, mode)].add(a)
        for (e, mode), alphas in key.items():
            tot += 1
            if len(alphas) > 1:
                dup_same_mode.append((fam.get("id"), fam.get("dataset"), fam.get("field"), mode, len(alphas)))

print("按（表达式, 模式）分组共 %d 组" % tot)
print("同表达式 + 同模式出现多个 alpha（= 真重复投递）：%d 组" % len(dup_same_mode))
for x in dup_same_mode[:12]:
    print("   ", x)
if dup_same_mode:
    from collections import Counter
    print("\n按模式分布：", Counter(x[3] for x in dup_same_mode))
    print("按数据集 top5：", Counter(x[1] for x in dup_same_mode).most_common(5))
