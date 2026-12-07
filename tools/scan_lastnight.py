# -*- coding: utf-8 -*-
"""扫昨晚（2026-11-25 18:00 之后）USA / ASI 跑出的有信号种子（U5：一阶 Sh≥1.2 且 Fit≥0.8）。"""
import json, re, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
SINCE = "2026-11-25T18:00"
SH_RE = re.compile(r"一阶最好 \|Sharpe\| ([\d.]+)")
FIT_RE = re.compile(r"[Ff]it(?:ness)? ([\d.]+)")

for name in ("smart_usa_d1_ra", "smart_asi_pp"):
    p = ROOT / "30_runs" / name / "families.jsonl"
    if not p.exists():
        continue
    rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    night = [r for r in rows if (r.get("closed") or "") >= SINCE]
    print(f"\n{'='*74}\n{name}: 共 {len(rows)} 族，昨晚 {len(night)} 族")
    seeds, near, done = [], [], []
    for r in night:
        reason = r.get("reason") or ""
        m = SH_RE.search(reason)
        sh = float(m.group(1)) if m else None
        if r.get("verdict") in ("READY", "SUBMITTABLE"):
            done.append(r)
        elif sh is not None and sh >= 1.2:
            seeds.append({**r, "first_sh": sh})
        elif sh is not None and sh >= 1.0:
            near.append({**r, "first_sh": sh})
    print(f"  可交/全过: {len(done)}   一阶 Sh>=1.2: {len(seeds)}   一阶 1.0~1.2: {len(near)}")
    for r in done:
        print(f"    [可交] {r['id']} {r['field']} ({r['dataset']}) {r.get('verdict')}")
    seeds.sort(key=lambda r: -r["first_sh"])
    for r in seeds[:20]:
        print(f"    {r['first_sh']:.2f}  {r['id']} {r['field']} ({r['dataset']}) {r.get('verdict')} | {r.get('reason','')[:60]}")
    # 打印 verdict 分布
    from collections import Counter
    print("  verdict:", dict(Counter(r.get("verdict") for r in night)))
