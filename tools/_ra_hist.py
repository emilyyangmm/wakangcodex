# -*- coding: utf-8 -*-
"""历史 RA 批次的 child 表现：有没有过 2 个可提交的。"""
import sys, json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()

kids = json.load(open(ROOT/"30_runs"/"ra_children.json", encoding="utf-8"))
by_parent = collections.defaultdict(list)
for k in kids:
    by_parent[k["parent"]].append(k)

print(f"共 {len(by_parent)} 个 parent 有 child 数据\n")
ok_parents = []
for p, ch in by_parent.items():
    good = []
    for k in ch:
        fails = [x.get("name") for x in k["checks"] if x.get("result") == "FAIL"]
        if not fails and abs(k["sharpe"] or 0) >= 1.58 and (k["fitness"] or 0) >= 1.0:
            good.append(k)
    if len(good) >= 2:
        ok_parents.append((p, good, ch))

print(f"能凑到 ≥2 个零 FAIL child 的 parent: {len(ok_parents)} 个\n")
ok_parents.sort(key=lambda x: -len(x[1]))
for p, good, ch in ok_parents[:12]:
    print(f"parent {p}: {len(good)}/{len(ch)} 个 child 可交")
    for k in ch:
        fails = [x.get("name") for x in k["checks"] if x.get("result") == "FAIL"]
        mark = "✅" if k in good else "❌"
        print(f"   {mark} {k['id']} {k['region']:>3}/{k['universe']:<10} Sh={k['sharpe']:>5.2f} "
              f"Fit={k['fitness']:>5.2f} TVR={k['turnover']:>6.2%} mg={(k['margin'] or 0)*1e4:>5.1f}bp "
              f"FAIL={fails[:2]}")
    print()
