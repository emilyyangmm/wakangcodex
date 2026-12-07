# -*- coding: utf-8 -*-
"""打印回测器某家族的全部 FULL 行（按 fitness 排序）。
用法: py.cmd tools/_dbg_fam.py f01659 [f01660 ...]
"""
import sys, json

st = json.load(open("30_runs/smart_usa_d1_ra/state.json", encoding="utf-8"))
fams = st["families"]

for w in sys.argv[1:]:
    f = fams.get(w)
    if not f:
        print(w, "未找到")
        continue
    print("=" * 78)
    print(f"{w}  field={f.get('field')}  ds={f.get('dataset')}  type={f.get('type')}  stage={f.get('stage')}")
    print(f"  seed_alpha={f.get('seed_alpha')}")
    rows = f.get("full_rows") or []
    print(f"  full_rows={len(rows)} 条，按 fitness 排序：")
    for r in sorted(rows, key=lambda x: -(x.get("fitness") or 0)):
        print(f"   fit={r.get('fitness'):>6} sh={r.get('sharpe'):>6} tvr={r.get('turnover')} "
              f"mg={r.get('margin_bp')} mech={r.get('mechanism')} status={r.get('status')} alpha={r.get('alpha')}")
        print(f"      expr={r.get('expr')}")
