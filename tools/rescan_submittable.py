# -*- coding: utf-8 -*-
"""按 2026-11-26 新规则重扫平台存量：找出「硬项全过 + 换手在主题带 + 只差 PC」的可交候选。

不跑模拟、不碰 /check，只读 30_runs/platform_alphas.jsonl 的历史快照。
PC 一律是 PENDING（P9/P21），所以判据只看硬项 + 换手 + 数据集。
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


def audit(r):
    """返回 (fails, pending)。只认 REGULAR/FULL/有持仓。"""
    fails, pending = [], []
    checks = {c.get("name"): c for c in (r.get("checks") or [])}
    for name in REQUIRED:
        if name not in checks:
            pending.append(f"MISSING_{name}")
    for name, c in checks.items():
        res = c.get("result")
        if name in CORR or name == "POWER_POOL_CORRELATION":
            if res == "FAIL":
                fails.append(name)
            else:
                pending.append(name)          # 相关性：未提交永远 PENDING
            continue
        if res == "FAIL":
            fails.append(name)
        elif res in ("PENDING", "ERROR") and name not in SUBMIT_TIME:
            pending.append(name)
    if (r.get("margin") or 0) < 1e-4:
        fails.append("MARGIN")
    return sorted(set(fails)), sorted(set(pending))


pool = []
for r in rows:
    if r.get("type") != "REGULAR" or r.get("mode") != "FULL":
        continue
    if r.get("region") != "USA":
        continue
    if (r.get("longCount") or 0) + (r.get("shortCount") or 0) <= 0 or not (r.get("code") or ""):
        continue
    fails, pending = audit(r)
    if fails:
        continue
    if not (set(pending) <= CORR):            # 还差别的读数，不能算可交
        continue
    fs = [t for t in TOKEN.findall(r["code"]) if t in f2ds]
    if not fs:
        continue
    dss = sorted({f2ds[f] for f in fs})
    pool.append({**r, "fields": fs, "dss": dss, "pending": pending})

print(f"硬项全过 + 只差相关性（USA REGULAR FULL）: {len(pool)} 条")

zone = [r for r in pool if 0.15 <= (r.get("turnover") or 0) <= 0.30]
print(f"其中换手在 15~30% 主题带: {len(zone)} 条")

# 按字段去重，每字段留 Fit 最高
by_field = collections.defaultdict(list)
for r in zone:
    by_field[r["fields"][0]].append(r)
print(f"去字段后: {len(by_field)} 个字段\n")

best = sorted((max(v, key=lambda r: (r.get("fitness") or 0)) for v in by_field.values()),
              key=lambda r: -(r.get("fitness") or 0))
for r in best[:30]:
    print(f"  {r['id']} Sh={r['sharpe']:>5.2f} Fit={r['fitness']:>5.2f} TVR={r['turnover']:>6.2%} "
          f"mg={(r['margin'] or 0)*1e4:>5.1f}bp dd={(r['drawdown'] or 0):>5.2%} {r['fields'][0][:44]}")

json.dump(best, open(ROOT/"30_runs"/"submittable_usa.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"\n-> 30_runs/submittable_usa.json（{len(best)} 个字段各一条）")
