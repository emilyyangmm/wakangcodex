# -*- coding: utf-8 -*-
"""把未提交候选与已提交 alpha 做字段指纹比对，剔除同族，估算真正剩余空间。"""
import json, re, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
rows = [json.loads(l) for l in (ROOT/"30_runs"/"platform_alphas.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
subs = json.load(open(ROOT/"30_runs"/"submitted_alphas.json", encoding="utf-8"))

FIELD = re.compile(r"[a-z][a-z0-9_]{5,}")
STOP = {"winsorize","ts_backfill","group_rank","group_zscore","ts_rank","ts_zscore","densify",
        "bucket","range","sector","industry","subindustry","market","close","volume","returns",
        "adv20","cap","decay","linear","mean","std","power","rank","reverse","trade_when","hump"}

def fields(code):
    return {f for f in FIELD.findall(code or "") if f not in STOP}

def fails(r):
    return [c.get("name") for c in (r.get("checks") or []) if c.get("result") == "FAIL"]

pool = [r for r in rows
        if r.get("type") == "REGULAR" and r.get("mode") == "FULL"
        and (r.get("longCount") or 0) + (r.get("shortCount") or 0) > 0
        and (r.get("code") or "")
        and abs(r.get("sharpe") or 0) >= 1.58 and (r.get("fitness") or 0) >= 1.0
        and not fails(r)]

# 已提交按区域建字段集合
sub_by_reg = collections.defaultdict(list)
for s in subs:
    sub_by_reg[s["region"]].append(fields(s.get("code")))

print(f"零 FAIL 候选 {len(pool)} 条\n")
print("== 与已提交是否共用主字段 ==")
for reg in ("USA", "IND", "GLB"):
    cand = [r for r in pool if r["region"] == reg]
    used = sub_by_reg.get(reg, [])
    fresh, dup = [], 0
    for r in cand:
        fs = fields(r["code"])
        # 主字段 = code 里最长的那个自定义字段
        main = max(fs, key=len) if fs else ""
        hit = any(main in s for s in used)
        if hit:
            dup += 1
        else:
            fresh.append(r)
    fams = collections.defaultdict(list)
    for r in fresh:
        fs = fields(r["code"])
        fams[tuple(sorted(fs))[:3]].append(r)
    print(f"  {reg}: 候选 {len(cand)} 条，与已提交共字段 {dup} 条，**全新 {len(fresh)} 条 / {len(fams)} 族**")

# IND 全新族最强 15 条
cand = [r for r in pool if r["region"] == "IND"]
used = sub_by_reg.get("IND", [])
fresh = [r for r in cand if not any((max(fields(r["code"]), key=len, default="") in s) for s in used)]
fams = collections.defaultdict(list)
for r in fresh:
    fams[tuple(sorted(fields(r["code"])))[:3]].append(r)
best = sorted((max(v, key=lambda x: -(x.get("fitness") or 0)) for v in fams.values()),
              key=lambda r: -(r.get("fitness") or 0))
print(f"\n== IND 全新族最强 15（共 {len(fams)} 族）==")
for r in best[:15]:
    sub = next((c.get("value") for c in (r.get("checks") or []) if c.get("name") == "LOW_SUB_UNIVERSE_SHARPE"), None)
    print(f"  {r['id']} Sh={r['sharpe']:>5.2f} Fit={r['fitness']:>5.2f} TVR={r['turnover']:>6.2%} "
          f"mg={(r['margin'] or 0)*1e4:>5.1f}bp dd={(r['drawdown'] or 0):>5.2%} sub={sub}")
