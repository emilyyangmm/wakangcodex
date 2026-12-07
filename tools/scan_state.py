# -*- coding: utf-8 -*-
"""扫回测器 state.json 全部家族的 full_rows，筛出「Sharpe≥1.58 且 Fitness≥1.0」的候选。
这是完整候选池，不依赖 ledger 落盘（还在跑的家族也算）。

用法: py.cmd tools/scan_state.py [min_sh=1.58] [min_fit=1.0] [max_dd=0.35]
"""
import sys, json

MIN_SH = float(sys.argv[1]) if len(sys.argv) > 1 else 1.58
MIN_FIT = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
MAX_DD = float(sys.argv[3]) if len(sys.argv) > 3 else 0.35

st = json.load(open("30_runs/smart_usa_d1_ra/state.json", encoding="utf-8"))

# families 是活跃家族；closed 可能是已关闭的
pools = []
for k in ("families", "closed"):
    v = st.get(k)
    if isinstance(v, dict):
        pools.extend(v.values())
    elif isinstance(v, list):
        pools.extend(v)
print(f"家族总数: {len(pools)}（families={len(st.get('families') or {})}, closed={len(st.get('closed') or {}) if isinstance(st.get('closed'), (dict, list)) else 0}）")

rows = []
for f in pools:
    if not isinstance(f, dict):
        continue
    for r in (f.get("full_rows") or []):
        sh = r.get("sharpe") or 0
        fit = r.get("fitness") or 0
        if sh >= MIN_SH and fit >= MIN_FIT:
            rows.append(dict(
                fam=f.get("id"), field=f.get("field"), ds=f.get("dataset"), typ=f.get("type"),
                stage=f.get("stage"), alpha=r.get("alpha"),
                sh=sh, fit=fit, tvr=r.get("turnover") or 0,
                mg=r.get("margin_bp") or 0, mech=r.get("mechanism"),
                long=r.get("long"), short=r.get("short"), expr=r.get("expr"),
            ))

print(f"\n命中 {len(rows)} 条（Sh≥{MIN_SH} · Fit≥{MIN_FIT}）\n")
print(f"{'fit':>6} {'sh':>5} {'tvr':>7} {'margin':>8} {'L/S':>10}  {'dataset':<18} {'field':<34} alpha")
for r in sorted(rows, key=lambda x: -x["fit"]):
    ls = f"{r['long']}/{r['short']}" if r["long"] is not None else "-"
    print(f"{r['fit']:6.2f} {r['sh']:5.2f} {r['tvr']:7.3f} {r['mg']:8.1f} {ls:>10}  "
          f"{(r['ds'] or '')[:18]:<18} {(r['field'] or '')[:34]:<34} {r['alpha']}")

# 按数据集汇总
import collections
print("\n按数据集汇总:")
for k, v in collections.Counter(r["ds"] for r in rows).most_common(15):
    print(f"  {k}: {v}")
