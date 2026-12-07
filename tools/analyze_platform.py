# -*- coding: utf-8 -*-
"""分析平台全量 alpha：只认 REGULAR，剔 SUPER、QUICK、无持仓、有 FAIL。"""
import json, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
rows = [json.loads(l) for l in (ROOT/"30_runs"/"platform_alphas.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
print(f"总计 {len(rows)} 条\n")

print("== type ==")
for k, v in collections.Counter(r.get("type") for r in rows).most_common():
    print(f"  {k}: {v}")
print("== mode ==")
for k, v in collections.Counter(r.get("mode") for r in rows).most_common():
    print(f"  {k}: {v}")

reg = [r for r in rows if r.get("type") == "REGULAR"]
print(f"\nREGULAR: {len(reg)} 条")

print("\n== REGULAR 按 region/universe ==")
for k, v in collections.Counter((r["region"], r["universe"], r["delay"]) for r in reg).most_common(15):
    print(f"  {k}: {v}")


def fails(r):
    return [c.get("name") for c in (r.get("checks") or []) if c.get("result") == "FAIL"]


def base_ok(r):
    return (r.get("mode") == "FULL"
            and (r.get("longCount") or 0) + (r.get("shortCount") or 0) > 0
            and (r.get("code") or "") != "")


pool = [r for r in reg if base_ok(r)]
print(f"\nREGULAR + FULL + 有持仓 + 有 code: {len(pool)} 条")

for label, sh_min, fit_min in (("Sh>=1.58 & Fit>=1.0", 1.58, 1.0),
                               ("Sh>=1.58 & Fit>=1.2", 1.58, 1.2),
                               ("Sh>=2.0 & Fit>=1.3", 2.0, 1.3)):
    hit = [r for r in pool if abs(r.get("sharpe") or 0) >= sh_min and (r.get("fitness") or 0) >= fit_min]
    clean = [r for r in hit if not fails(r)]
    print(f"  {label}: {len(hit)} 条，其中零 FAIL {len(clean)} 条")

print("\n== 零 FAIL 的 REGULAR 候选（按 Fit 降序，前 30）==")
cand = [r for r in pool if abs(r.get("sharpe") or 0) >= 1.58 and (r.get("fitness") or 0) >= 1.0 and not fails(r)]
cand.sort(key=lambda r: -(r.get("fitness") or 0))
for r in cand[:30]:
    sub = next((c.get("value") for c in (r.get("checks") or []) if c.get("name") == "LOW_SUB_UNIVERSE_SHARPE"), None)
    print(f"  {r['id']} Sh={r['sharpe']:>5.2f} Fit={r['fitness']:>5.2f} TVR={r['turnover']:>6.2%} "
          f"margin={(r['margin'] or 0)*1e4:>6.2f}bp dd={(r['drawdown'] or 0):>5.2%} sub={sub} "
          f"{r['region']}/{r['universe']}/D{r['delay']}")
