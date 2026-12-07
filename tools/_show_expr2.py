import json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
D = ROOT/"30_runs/wave_sm_usa_d1_ra"
res = [json.loads(l) for l in (D/"results.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
jobs = {}
for l in (D/"jobs.jsonl").read_text(encoding="utf-8").splitlines():
    if l.strip():
        j = json.loads(l); jobs[j["job"]] = j
for r in res:
    if r.get("tag") in {"f00025", "f00011"}:
        j = jobs.get(r["job"], {})
        print(f"[{r['tag']}] {r['alpha']} Sh={r.get('sharpe')} Fit={r.get('fitness')} "
              f"tvr={(r.get('turnover') or 0)*100:.1f}% m={r.get('margin_bp')}")
        print("   ", j.get("expr") or (j.get("case") or {}).get("expr"))
