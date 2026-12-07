# -*- coding: utf-8 -*-
"""统计 RA_CHILD 的共同特征：区域、字段来源、检查项差异。"""
import json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
rows = [json.loads(l) for l in (ROOT/"30_runs"/"platform_alphas.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
ra = [r for r in rows if r.get("type") == "RA_CHILD"]
reg = [r for r in rows if r.get("type") == "REGULAR"]
print(f"RA_CHILD {len(ra)} 条 / REGULAR {len(reg)} 条\n")
print("RA_CHILD 按 region/universe:")
for k, v in collections.Counter((r["region"], r["universe"]) for r in ra).most_common(10):
    print(f"  {k}: {v}")
print("\nRA_CHILD 独有的检查项名:")
ra_names = set(n for r in ra for n in [c.get("name") for c in (r.get("checks") or [])])
reg_names = set(n for r in reg for n in [c.get("name") for c in (r.get("checks") or [])])
print("  只在 RA_CHILD:", sorted(ra_names - reg_names))
print("  只在 REGULAR:", sorted(reg_names - ra_names))
print("\nRA_CHILD 的 code 样本:")
for r in ra[:6]:
    print(f"  {r['id']}: {r['code']}")
