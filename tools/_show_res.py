import json, sys
from pathlib import Path
p = Path(sys.argv[1])
d = json.loads(p.read_text(encoding="utf-8"))
rows = d if isinstance(d, list) else d.get("results") or d.get("rows") or []
for r in rows:
    print({k: r.get(k) for k in ("tag","alpha","sharpe","fitness","turnover","margin_bp","long","short","mode")})
