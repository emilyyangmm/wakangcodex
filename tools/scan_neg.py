# -*- coding: utf-8 -*-
"""扫所有批次的 read.json，找 Sharpe 明显为负（<-1.0）的结果 —— 这些取反后可能合格。
用户 15:42 提醒：负 Sharpe 必须取反再评估。

用法: py.cmd tools/scan_neg.py [阈值=-1.0]
"""
import sys, json, glob, os

TH = float(sys.argv[1]) if len(sys.argv) > 1 else -1.0
rows = []
for p in sorted(glob.glob("30_runs/ra_tune_*/read.json")):
    tag = os.path.basename(os.path.dirname(p))
    try:
        data = json.load(open(p, encoding="utf-8"))
    except Exception:
        continue
    if not isinstance(data, list):
        continue
    for r in data:
        sh = r.get("sh")
        if sh is None:
            continue
        if sh < TH:
            rows.append(dict(batch=tag, t=r.get("tag"), alpha=r.get("alpha"),
                             sh=sh, fit=r.get("fit"), tvr=r.get("tvr"),
                             margin=r.get("margin_bp"), sub=r.get("sub_ratio")))

print(f"Sharpe < {TH} 的结果：{len(rows)} 条（取反后 Sharpe = |Sh|）\n")
print(f"{'|Sh|':>6} {'Sh':>7} {'|Fit|':>6} {'tvr':>7} {'margin':>7} {'sub':>7}  {'batch':<14} alpha")
for r in sorted(rows, key=lambda x: x["sh"]):
    print(f"{abs(r['sh']):6.2f} {r['sh']:7.2f} {abs(r['fit'] or 0):6.2f} "
          f"{(r['tvr'] or 0):7.3f} {(r['margin'] or 0):7.2f} {(r['sub'] if r['sub'] is not None else 0):7.3f}  "
          f"{r['batch']:<14} {r['alpha']}")
