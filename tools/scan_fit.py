# -*- coding: utf-8 -*-
"""扫回测器全部家族 full_rows，按 Fitness 排序（不看 Sharpe），
用于找「Fit 极高但 Sharpe 差一点」的族 —— risk59 就是这样被发现的。

用法: py.cmd tools/scan_fit.py [min_fit=1.5] [min_sh=1.0]
"""
import sys, json, collections

MIN_FIT = float(sys.argv[1]) if len(sys.argv) > 1 else 1.5
MIN_SH = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0

st = json.load(open("30_runs/smart_usa_d1_ra/state.json", encoding="utf-8"))
pools = []
for k in ("families", "closed"):
    v = st.get(k)
    if isinstance(v, dict):
        pools.extend(v.values())
    elif isinstance(v, list):
        pools.extend(v)

rows = []
for f in pools:
    if not isinstance(f, dict):
        continue
    for r in (f.get("full_rows") or []):
        fit = r.get("fitness") or 0
        sh = r.get("sharpe") or 0
        if fit >= MIN_FIT and abs(sh) >= MIN_SH:
            rows.append(dict(fam=f.get("id"), field=f.get("field"), ds=f.get("dataset"),
                             typ=f.get("type"), stage=f.get("stage"), alpha=r.get("alpha"),
                             sh=sh, fit=fit, tvr=r.get("turnover") or 0,
                             mg=r.get("margin_bp") or 0))

print(f"命中 {len(rows)} 条（Fit≥{MIN_FIT} · |Sh|≥{MIN_SH}），按 Fit 排序\n")
print(f"{'fit':>6} {'sh':>5} {'tvr':>7} {'margin':>8}  {'dataset':<22} {'field':<36} alpha")
for r in sorted(rows, key=lambda x: -x["fit"]):
    print(f"{r['fit']:6.2f} {r['sh']:5.2f} {r['tvr']:7.3f} {r['mg']:8.1f}  "
          f"{(r['ds'] or '')[:22]:<22} {(r['field'] or '')[:36]:<36} {r['alpha']}")

print("\n按数据集汇总:")
for k, v in collections.Counter(r["ds"] for r in rows).most_common(15):
    print(f"  {k}: {v}")
