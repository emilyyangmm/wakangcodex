"""甜点区实证：把我们自己跑过的所有结果，按字段的 alphaCount 分桶算命中率。

结论用于回答「选字段的甜点区在哪」。
"""
import json
import pathlib
import sqlite3
from collections import defaultdict

ROOT = pathlib.Path(".")
con = sqlite3.connect(ROOT / "foundation" / "field_meta.sqlite")
meta = {}
for f, a, t, ds in con.execute(
        "SELECT field, alphas, type, dataset FROM field_meta WHERE region='USA'"):
    meta[f] = (a, t, ds)
con.close()

# 收集所有结果 + 对应字段
rows = []
for d in sorted((ROOT / "30_runs").glob("wave_*")):
    jp, rl = d / "jobs.jsonl", d / "results.jsonl"
    if not (jp.exists() and rl.exists()):
        continue
    # tag -> field
    tf = {}
    for ln in jp.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        try:
            j = json.loads(ln)
        except Exception:  # noqa: BLE001
            continue
        flds = (j.get("case") or {}).get("fields") or []
        if flds:
            tf[j.get("tag")] = flds[0]
    for ln in rl.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
        except Exception:  # noqa: BLE001
            continue
        if r.get("status") != "OK":
            continue
        # 用 note 里的字段名回退
        fld = None
        note = r.get("note") or ""
        parts = [p.strip() for p in note.split(" · ")]
        for p in parts:
            if p in meta:
                fld = p
                break
        if not fld:
            continue
        rows.append((fld, r.get("sharpe") or 0, r.get("fitness") or 0))

print("可用结果记录:", len(rows))

BUCKETS = [(0, 0, "0（无人用）"), (1, 2, "1-2"), (3, 5, "3-5"),
           (6, 10, "6-10"), (11, 20, "11-20"), (21, 50, "21-50"),
           (51, 200, "51-200"), (201, 10**9, "200+")]
stat = defaultdict(lambda: {"n": 0, "hit": 0, "hit2": 0, "best": 0.0})
for fld, sh, fi in rows:
    a = meta.get(fld, (None,))[0]
    if a is None:
        continue
    for lo, hi, name in BUCKETS:
        if lo <= a <= hi:
            s = stat[name]
            s["n"] += 1
            if sh >= 1.2 and fi >= 0.7:
                s["hit"] += 1
            if sh >= 1.58 and fi >= 1.0:
                s["hit2"] += 1
            s["best"] = max(s["best"], sh)
            break

print(f"{'alphaCount':<14}{'样本':>7}{'≥1.2/0.7':>10}{'率':>7}{'≥1.58/1.0':>11}{'率':>7}{'最好Sh':>8}")
for lo, hi, name in BUCKETS:
    s = stat.get(name)
    if not s or s["n"] == 0:
        continue
    r1 = s["hit"] / s["n"] * 100
    r2 = s["hit2"] / s["n"] * 100
    print(f"{name:<14}{s['n']:>7}{s['hit']:>10}{r1:>6.1f}%{s['hit2']:>11}{r2:>6.1f}%{s['best']:>8.2f}")
