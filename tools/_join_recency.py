import json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
fam = {}
for l in (ROOT/"30_runs/smart_usa_d1_ra/families.jsonl").read_text(encoding="utf-8").splitlines():
    if l.strip():
        d = json.loads(l); fam[d["id"]] = d
rows = json.loads((ROOT/"40_analysis/recency_scan_usa_d1_ra.json").read_text(encoding="utf-8"))
print(f"{'族':8}{'字段':46}{'数据集':20}{'近两年':>7}{'全期':>7}  逐年(2020-)")
for r in sorted(rows, key=lambda x: -(x["recent2y"] or -9)):
    f = fam.get(r["tag"], {})
    ser = " ".join(f"{y}:{s}" for y, s in r["yearly"] if y >= 2020)
    print(f"{r['tag']:8}{(f.get('field') or '?')[:44]:46}{(f.get('dataset') or '?')[:18]:20}"
          f"{r['recent2y']!s:>7}{r['sharpe']!s:>7}  {ser}")
