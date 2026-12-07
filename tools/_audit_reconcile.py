# -*- coding: utf-8 -*-
"""统计「对账窗口」是否造成重复投递：同一表达式被投了 ≥2 次吗？

用户 2026-11-28 审查提出的推断（约 6 分钟没在历史里找到就重投，而模拟最长 30 分钟），
这条要靠事件日志证伪/证实，不能拍脑袋。
"""
import json
import os
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

FILES = ["30_runs/_events.jsonl",
         "30_runs/smart_usa_d1_sweet/events.jsonl",
         "30_runs/smart_usa_d1_ra/events.jsonl"]

kinds = Counter()
per_file = {}
for f in FILES:
    if not os.path.exists(f):
        continue
    rows = []
    for line in open(f, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    per_file[f] = rows
    for r in rows:
        kinds[r.get("kind") or r.get("event") or "?"] += 1

print("事件文件：", {k: len(v) for k, v in per_file.items()})
print("\n与对账/重投相关的事件计数：")
for k in sorted(kinds):
    if any(w in k for w in ("requeue", "reconcil", "repost", "uncertain", "hard_timeout", "cancel", "retry")):
        print("  %-28s %d" % (k, kinds[k]))

# 同一 job 被 post 了几次
posts = defaultdict(list)
for f, rows in per_file.items():
    for r in rows:
        k = r.get("kind") or r.get("event")
        if k in ("post", "posted", "job_posted", "post_uncertain"):
            jid = r.get("job") or r.get("batch")
            if jid:
                posts[jid].append((k, r.get("ts")))
multi = {j: v for j, v in posts.items() if len(v) > 1}
print("\n被投递 >1 次的 job：%d 个（总 %d 个有记录）" % (len(multi), len(posts)))
for j, v in list(multi.items())[:5]:
    print("  ", j, [x[0] for x in v])

# 直接看 families.jsonl 里同一 expr 出现几个 alpha（重复投递的最终证据）
dup_expr = 0
tot_expr = 0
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
        seen = defaultdict(set)
        for row in fam.get("full_rows") or []:
            e = (row.get("expr") or "").strip()
            a = row.get("alpha")
            if e and a:
                seen[e].add(a)
        for e, alphas in seen.items():
            tot_expr += 1
            if len(alphas) > 1:
                dup_expr += 1
print("\nfamilies.jsonl 里同一表达式对应多个 alpha 的情况：%d / %d" % (dup_expr, tot_expr))
