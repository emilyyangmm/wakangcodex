# -*- coding: utf-8 -*-
"""扫「零 FAIL + 换手低于 15%」的 USA 候选：换手出带不是问题，调 decay 就能拉进 15~30%。

E5QrRdaL 就是这么救出来的：原换手 10.81%，decay 7->2 后 17.31%，Sharpe 反而从 2.65 涨到 2.84。
所以低换手是「待开发」而不是「不合格」。
"""
import json, re, sqlite3, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
rows = [json.loads(l) for l in (ROOT/"30_runs"/"platform_alphas.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

con = sqlite3.connect(ROOT / "foundation" / "fields.sqlite")
f2ds = {f: d for f, d in con.execute("SELECT field, ds FROM fields WHERE region='USA'")}
con.close()
TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
CORR = {"PROD_CORRELATION", "SELF_CORRELATION"}
SUBMIT_TIME = {"DATA_DIVERSITY", "REGULAR_SUBMISSION", "MATCHES_THEMES", "QUOTA",
               "ALPHA_SUBMISSIONS_QUOTA", "DATA_OVERUSE", "POWER_POOL_CORRELATION"}
REQUIRED = ("LOW_SHARPE", "LOW_FITNESS", "LOW_TURNOVER", "HIGH_TURNOVER",
            "CONCENTRATED_WEIGHT", "LOW_SUB_UNIVERSE_SHARPE")


def clean(r):
    checks = {c.get("name"): c for c in (r.get("checks") or [])}
    if any(n not in checks for n in REQUIRED):
        return False
    for name, c in checks.items():
        res = c.get("result")
        if name in CORR:
            if res == "FAIL":
                return False
            continue
        if name in SUBMIT_TIME:
            continue
        if res in ("FAIL", "PENDING", "ERROR"):
            return False
    return (r.get("margin") or 0) >= 1e-4


pool = []
for r in rows:
    if r.get("type") != "REGULAR" or r.get("mode") != "FULL" or r.get("region") != "USA":
        continue
    if (r.get("longCount") or 0) + (r.get("shortCount") or 0) <= 0 or not (r.get("code") or ""):
        continue
    tvr = r.get("turnover") or 0
    if not (0.04 <= tvr < 0.15):
        continue
    if not clean(r):
        continue
    fs = [t for t in TOKEN.findall(r["code"]) if t in f2ds]
    if not fs:
        continue
    dss = sorted({f2ds[f] for f in fs})
    pool.append({**r, "fields": fs, "dss": dss})

print(f"零 FAIL + 换手 4~15%: {len(pool)} 条")
lean = [r for r in pool if len(r["fields"]) <= 5 and len(r["dss"]) <= 2]
print(f"其中少腿（字段<=5 且 库<=2）: {len(lean)} 条\n")

by_field = collections.defaultdict(list)
for r in lean:
    by_field[r["fields"][0]].append(r)
print(f"去字段后: {len(by_field)} 个字段\n")
best = sorted((max(v, key=lambda r: (r.get("fitness") or 0)) for v in by_field.values()),
              key=lambda r: -(r.get("fitness") or 0))
print("=== 少腿 + 低换手（按 Fit 降序，前 25）===")
for r in best[:25]:
    print(f"  {r['id']} Sh={r['sharpe']:>5.2f} Fit={r['fitness']:>5.2f} TVR={r['turnover']:>6.2%} "
          f"mg={(r['margin'] or 0)*1e4:>5.1f}bp dd={(r['drawdown'] or 0):>5.2%} "
          f"f={len(r['fields'])} ds={'/'.join(r['dss'])[:26]} {r['fields'][0][:30]}")
json.dump(best, open(ROOT/"30_runs"/"lowtvr_lean.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"\n-> 30_runs/lowtvr_lean.json（{len(best)} 个字段）")
