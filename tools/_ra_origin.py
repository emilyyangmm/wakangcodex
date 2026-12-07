# -*- coding: utf-8 -*-
"""RA_CHILD 创建时间分布 + 用户 SUPER 清单，判断它是不是平台自动生成。"""
import json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
rows = [json.loads(l) for l in (ROOT/"30_runs"/"platform_alphas.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
ra = [r for r in rows if r.get("type") == "RA_CHILD"]
reg = [r for r in rows if r.get("type") == "REGULAR"]
print("RA_CHILD 创建日期分布:")
for k, v in sorted(collections.Counter((r.get("created") or "")[:10] for r in ra).items()):
    print(f"  {k}: {v}")
print("\nREGULAR 创建日期分布（对照）:")
for k, v in sorted(collections.Counter((r.get("created") or "")[:10] for r in reg).items())[-8:]:
    print(f"  {k}: {v}")
print("\nRA_CHILD 的 decay/neut 分布:")
for k, v in collections.Counter((r.get("decay"), r.get("neut")) for r in ra).most_common(6):
    print(f"  {k}: {v}")
print("\nRA_CHILD 检查项里 FAIL 的比例:")
n_fail = sum(1 for r in ra if any(c.get("result")=="FAIL" for c in (r.get("checks") or [])))
print(f"  {n_fail}/{len(ra)} 条带 FAIL")
