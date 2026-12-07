# -*- coding: utf-8 -*-
"""从 state.json 的 closed 家族里解析「一阶最好 |Sharpe|」，按用户标准筛有信号的字段。
用户口径：一阶 Sharpe > 1.2 就算有信号（值得调），健康线 0.8。

用法: py.cmd tools/scan_first.py [min_first_sh=1.2]
"""
import sys, json, re, collections

MIN = float(sys.argv[1]) if len(sys.argv) > 1 else 1.2
st = json.load(open("30_runs/smart_usa_d1_ra/state.json", encoding="utf-8"))
closed = st.get("closed") or {}

rows = []
for fid, f in closed.items():
    if not isinstance(f, dict):
        continue
    reason = f.get("reason") or ""
    m = re.search(r"一阶最好 \|Sharpe\| ([\d.]+)", reason)
    if not m:
        continue
    v = float(m.group(1))
    rows.append(dict(fam=fid, field=f.get("field"), ds=f.get("dataset"),
                     verdict=f.get("verdict"), first=v, reason=reason[:80]))

sel = [r for r in rows if r["first"] > MIN]
print(f"closed 家族 {len(closed)} 个，能解析出一阶 Sharpe 的 {len(rows)} 个")
print(f"其中一阶 |Sharpe| > {MIN} 的：**{len(sel)} 个**\n")

print(f"{'first':>6}  {'dataset':<22} {'field':<46} {'verdict':<16}")
for r in sorted(sel, key=lambda x: -x["first"]):
    print(f"{r['first']:6.2f}  {(r['ds'] or '')[:22]:<22} {(r['field'] or '')[:46]:<46} {r['verdict']}")

print("\n按数据集汇总（一阶>%.1f）:" % MIN)
for k, v in collections.Counter(r["ds"] for r in sel).most_common(20):
    print(f"  {k}: {v}")
