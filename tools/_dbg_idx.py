import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import wave
for d in sorted((ROOT / "30_runs").glob("wave_*")):
    jp, rp = d / "jobs.jsonl", d / "results.jsonl"
    if not (jp.exists() and rp.exists()):
        continue
    hit = "K1" in jp.read_text(encoding="utf-8", errors="ignore")
    print(("K1 " if hit else "   "), d.name)
