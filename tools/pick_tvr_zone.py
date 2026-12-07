# -*- coding: utf-8 -*-
"""筛「换手 15~30%」+ 本地 SC<0.7 + Fit 高 的 USA 候选。"""
import json, re
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

# 解析本地 SC
sc = {}
log = (ROOT/"30_runs"/"_sc_batch.log")
if log.exists():
    for line in log.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"([A-Za-z0-9]{8})（USA）本地 SC = ([0-9.]+)", line)
        if m:
            sc[m.group(1)] = float(m.group(2))
# 补上最早那 8 条
for aid, v in {"P0MpLXJw":0.8907,"e7QMpoqg":0.9629,"mLok9qz9":0.8146,"d5KxJ7GY":0.9334,
               "wp9R7z0Q":0.8906,"3q0zap7Q":0.7517,"78YgP8MQ":0.7030,"N1Pk5jvo":0.7302}.items():
    sc.setdefault(aid, v)

rows = json.load(open(ROOT/"30_runs"/"usa_clean_candidates.json", encoding="utf-8"))
print(f"候选族 {len(rows)}，有 SC 读数 {len(sc)}\n")

zone = [r for r in rows if r["id"] in sc and 0.15 <= (r.get("turnover") or 0) <= 0.30]
print(f"换手 15~30% 且有 SC: {len(zone)} 条")
ok = [r for r in zone if sc[r["id"]] < 0.70]
print(f"其中本地 SC<0.70: {len(ok)} 条\n")

ok.sort(key=lambda r: sc[r["id"]])
print("=== 换手15~30% + SC<0.70，按 SC 升序 ===")
for r in ok:
    sub = next((c.get("value") for c in (r.get("checks") or []) if c.get("name") == "LOW_SUB_UNIVERSE_SHARPE"), None)
    print(f"  {r['id']} SC={sc[r['id']]:.4f} Sh={r['sharpe']:>5.2f} Fit={r['fitness']:>5.2f} "
          f"TVR={r['turnover']:>6.2%} mg={(r['margin'] or 0)*1e4:>5.1f}bp dd={(r['drawdown'] or 0):>5.2%} "
          f"sub={sub} ds={'/'.join(r['dss'])[:30]}")

print("\n=== 换手15~30% 但 SC>=0.70（剔除）===")
bad = [r for r in zone if sc[r["id"]] >= 0.70]
bad.sort(key=lambda r: sc[r["id"]])
for r in bad[:8]:
    print(f"  {r['id']} SC={sc[r['id']]:.4f} Fit={r['fitness']:>5.2f} TVR={r['turnover']:>6.2%}")
