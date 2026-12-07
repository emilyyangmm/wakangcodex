# -*- coding: utf-8 -*-
"""按区域统计零 FAIL 的 REGULAR 候选，并做同族去重。"""
import json, collections, re
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
rows = [json.loads(l) for l in (ROOT/"30_runs"/"platform_alphas.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

def fails(r):
    return [c.get("name") for c in (r.get("checks") or []) if c.get("result") == "FAIL"]

pool = [r for r in rows
        if r.get("type") == "REGULAR" and r.get("mode") == "FULL"
        and (r.get("longCount") or 0) + (r.get("shortCount") or 0) > 0
        and (r.get("code") or "")
        and abs(r.get("sharpe") or 0) >= 1.58
        and (r.get("fitness") or 0) >= 1.0
        and not fails(r)]

print(f"零 FAIL 候选总计: {len(pool)}\n")
print("== 按区域 ==")
byreg = collections.Counter(r["region"] for r in pool)
for k, v in byreg.most_common():
    print(f"  {k}: {v}")

# 同族去重：取 code 里出现的字段名集合做指纹
FIELD = re.compile(r"[a-z][a-z0-9_]{6,}")
def fam_key(r):
    fs = sorted(set(FIELD.findall(r.get("code") or "")))
    return "|".join(fs[:3]) if fs else (r.get("code") or "")[:40]

print("\n== 同族去重后（按字段指纹）==")
for reg, _ in byreg.most_common():
    sub = [r for r in pool if r["region"] == reg]
    fams = collections.defaultdict(list)
    for r in sub:
        fams[fam_key(r)].append(r)
    print(f"  {reg}: {len(sub)} 条 -> {len(fams)} 个族")

print("\n== 各族最强一条（全局 Top 25）==")
fams = collections.defaultdict(list)
for r in pool:
    fams[(r["region"], fam_key(r))].append(r)
best = []
for k, v in fams.items():
    v.sort(key=lambda r: -(r.get("fitness") or 0))
    best.append(v[0])
best.sort(key=lambda r: -(r.get("fitness") or 0))
for r in best[:25]:
    sub = next((c.get("value") for c in (r.get("checks") or []) if c.get("name") == "LOW_SUB_UNIVERSE_SHARPE"), None)
    print(f"  {r['id']} {r['region']:>3}/{r['universe']:<10} Sh={r['sharpe']:>5.2f} Fit={r['fitness']:>5.2f} "
          f"TVR={r['turnover']:>6.2%} mg={(r['margin'] or 0)*1e4:>5.1f}bp dd={(r['drawdown'] or 0):>5.2%} sub={sub}")
