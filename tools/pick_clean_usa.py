# -*- coding: utf-8 -*-
"""从 USA 零 FAIL 候选里挑「不在 intraday_pv_feats 库」的干净货，按族去重。"""
import json, re, sqlite3, collections
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

# 1. USA 字段白名单（field -> ds）
con = sqlite3.connect(ROOT / "foundation" / "fields.sqlite")
f2ds = {}
for field, ds in con.execute("SELECT field, ds FROM fields WHERE region='USA'"):
    f2ds[field] = ds
con.close()
print(f"USA 字段白名单 {len(f2ds)} 个")

TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
rows = [json.loads(l) for l in (ROOT/"30_runs"/"platform_alphas.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


def fails(r):
    return [c.get("name") for c in (r.get("checks") or []) if c.get("result") == "FAIL"]


def fields_of(code):
    return [t for t in TOKEN.findall(code or "") if t in f2ds]


pool = []
for r in rows:
    if r.get("type") != "REGULAR" or r.get("mode") != "FULL":
        continue
    if r.get("region") != "USA":
        continue
    if (r.get("longCount") or 0) + (r.get("shortCount") or 0) <= 0:
        continue
    if not (r.get("code") or ""):
        continue
    if abs(r.get("sharpe") or 0) < 1.58 or (r.get("fitness") or 0) < 1.0:
        continue
    if fails(r):
        continue
    fs = fields_of(r["code"])
    if not fs:
        continue
    dss = sorted({f2ds[f] for f in fs})
    pool.append({**r, "fields": fs, "dss": dss})

print(f"USA 零 FAIL 候选（可解析字段）: {len(pool)}")

# 2. 排除 intraday_pv_feats 与单库多腿
clean = [r for r in pool if "intraday_pv_feats" not in r["dss"]]
print(f"排除 intraday_pv_feats 后: {len(clean)}")

# 3. 按「数据集组合 + 主字段」去族
fams = collections.defaultdict(list)
for r in clean:
    key = (tuple(r["dss"]), tuple(sorted(r["fields"])[:2]))
    fams[key].append(r)
print(f"去族后: {len(fams)} 族")

best = []
for k, v in fams.items():
    v.sort(key=lambda r: -(r.get("fitness") or 0))
    best.append(v[0])
best.sort(key=lambda r: -(r.get("fitness") or 0))

print("\n按数据集统计（去族后 Top 200 内）:")
for k, v in collections.Counter(r["dss"][0] for r in best[:200]).most_common(15):
    print(f"  {k}: {v}")

print("\n=== Top 40 干净候选（不含 intraday_pv_feats）===")
for r in best[:40]:
    sub = next((c.get("value") for c in (r.get("checks") or []) if c.get("name") == "LOW_SUB_UNIVERSE_SHARPE"), None)
    print(f"  {r['id']} Sh={r['sharpe']:>5.2f} Fit={r['fitness']:>5.2f} TVR={r['turnover']:>6.2%} "
          f"mg={(r['margin'] or 0)*1e4:>5.1f}bp dd={(r['drawdown'] or 0):>5.2%} sub={sub} "
          f"ds={'/'.join(r['dss'])[:28]}")

json.dump(best, open(ROOT/"30_runs"/"usa_clean_candidates.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print(f"\n-> 30_runs/usa_clean_candidates.json ({len(best)} 族)")
