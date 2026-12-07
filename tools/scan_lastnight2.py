# -*- coding: utf-8 -*-
"""昨晚种子的数据集分布 + NEAR / PC_UNKNOWN 明细。"""
import json, re
from pathlib import Path
from collections import Counter
ROOT = Path(__file__).resolve().parent.parent
SINCE = "2026-11-25T18:00"
SH_RE = re.compile(r"一阶最好 \|Sharpe\| ([\d.]+)")

for name in ("smart_usa_d1_ra", "smart_asi_pp"):
    rows = [json.loads(l) for l in (ROOT/"30_runs"/name/"families.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    night = [r for r in rows if (r.get("closed") or "") >= SINCE]
    print(f"\n{'='*78}\n{name} 昨晚 {len(night)} 族")
    # 按 verdict 分组
    for v in ("NEAR", "PC_UNKNOWN", "EXHAUSTED"):
        sub = [r for r in night if r.get("verdict") == v]
        if not sub:
            continue
        print(f"\n  -- {v} ({len(sub)}) --")
        for r in sub[:15]:
            m = SH_RE.search(r.get("reason") or "")
            print(f"    {r['id']} {r['field']} ({r['dataset']}) 一阶={m.group(1) if m else '?'}")
            print(f"       {r.get('reason','')[:110]}")
    # 一阶 1.0~1.2 的数据集分布
    mid = []
    for r in night:
        m = SH_RE.search(r.get("reason") or "")
        if m and 1.0 <= float(m.group(1)) < 1.2:
            mid.append((float(m.group(1)), r))
    print(f"\n  -- 一阶 1.0~1.2 ({len(mid)}) 按数据集 --")
    for ds, n in Counter(r["dataset"] for _, r in mid).most_common(12):
        print(f"    {ds}: {n}")
    print("  明细（非 intraday_pv_feats）:")
    for sh, r in sorted(mid, reverse=True):
        if r["dataset"] != "intraday_pv_feats":
            print(f"    {sh:.2f}  {r['id']} {r['field']} ({r['dataset']}) {r.get('verdict')}")
