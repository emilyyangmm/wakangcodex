import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
D = ROOT/"30_runs/wave_sm_usa_d1_ra"
res = [json.loads(l) for l in (D/"results.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
jobs = {json.loads(l)["job"]: json.loads(l) for l in (D/"jobs.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()}
want = set(sys.argv[1:])
for r in res:
    if r.get("tag") in want and r.get("stage") == "FIRST":
        j = jobs.get(r["job"], {})
        print(f"[{r['tag']}] {r['alpha']} Sh={r.get('sharpe')} Fit={r.get('fitness')} tvr={(r.get('turnover') or 0)*100:.1f}% m={r.get('margin_bp')}")
        print("   ", j.get("expr") or (j.get("case") or {}).get("expr"))
