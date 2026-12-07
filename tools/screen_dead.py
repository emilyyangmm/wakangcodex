# -*- coding: utf-8 -*-
"""从 ledger 里筛「有信号但被单一包装埋没」的字段：
Sharpe 中等（0.8~1.6）+ margin 厚 + 换手低 —— 这类最可能被 sector/decay 配方救活。
用法: py.cmd tools/screen_dead.py [日期=2026-11-25]
"""
import sys, json, collections

date = sys.argv[1] if len(sys.argv) > 1 else "2026-11-25"

rows = []
for line in open("30_runs/ledger.jsonl", encoding="utf-8"):
    line = line.strip()
    if not line:
        continue
    try:
        d = json.loads(line)
    except Exception:
        continue
    if d.get("date") != date:
        continue
    b = d.get("best") or {}
    aid = b.get("aid") or b.get("alpha_id") or ""
    sh = b.get("sharpe") or 0
    fit = b.get("fitness") or 0
    tvr = b.get("tvr") or 0
    mg = b.get("margin")
    if mg is None:
        # margin(bp) ≈ fit 反推不可靠，跳过
        mg = 0
    rows.append(dict(tag=d.get("tag"), ds=d.get("dataset"), field=d.get("field"),
                     sh=sh, fit=fit, tvr=tvr, mg=mg, aid=aid,
                     verdict=d.get("verdict"), n=d.get("alphas")))

# 条件：Sharpe 中等（差一点到 1.58）+ 换手不过高 + 有 alpha id，排除已判死的 dl_riskfree 族
sel = [r for r in rows
       if 0.90 <= r["sh"] <= 1.60
       and 0.0 < r["tvr"] <= 0.35
       and r["aid"]
       and "dl_riskfree" not in (r["ds"] or "")]

print(f"{date}: 命中 {len(sel)} 条（sh 0.90~1.60 · tvr≤35% · 排除 dl_riskfree）\n")
print(f"{'sh':>5} {'fit':>5} {'tvr':>7} {'margin':>7} {'n':>3}  {'dataset':<22} {'field':<44} {'verdict':<12} alpha")
for r in sorted(sel, key=lambda x: -x["sh"]):
    print(f"{r['sh']:5.2f} {r['fit']:5.2f} {r['tvr']:7.3f} {r['mg']:7.1f} {r['n'] or 0:3d}  "
          f"{(r['ds'] or '')[:22]:<22} {(r['field'] or '')[:44]:<44} {(r['verdict'] or ''):<12} {r['aid']}")

print("\n按数据集汇总：")
for k, v in collections.Counter(r["ds"] for r in sel).most_common():
    print(f"  {k}: {v}")
