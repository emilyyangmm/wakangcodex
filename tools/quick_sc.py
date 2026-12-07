"""把今天所有 Quick 批次的出线汇总，算本地 SC，筛出值得 Full 的少数。"""
import json
import pathlib
import sys

sys.path.insert(0, "tools")
sys.path.insert(0, "lib")
import local_sc as L  # noqa: E402
from brain_client import BrainClient  # noqa: E402

TAGS = ["usa_p1", "mix_p1", "newds1", "sweet_usa"]
hits = []
for tag in TAGS:
    # 先读实时 results.jsonl（批次未跑完时只有这个）
    rl = pathlib.Path(f"30_runs/wave_{tag}/results.jsonl")
    data = []
    if rl.exists():
        for ln in rl.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            try:
                j = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            if j.get("status") == "OK" and (j.get("sharpe") or 0) >= 1.58 and (j.get("fitness") or 0) >= 1.0:
                data.append(j)
    if not data:
        continue
    for r in data:
        r["_tag"] = tag
        hits.append(r)
print("Quick 出线合计:", len(hits))

# 只保留换手在主题区间或接近的（14%~32%），减少 SC 计算量
cand = [r for r in hits if 0.14 <= (r.get("turnover") or 0) <= 0.32]
print("换手 14%~32%:", len(cand))

c = BrainClient(); c.login()
subs = {x.get("id") for x in L.list_submitted(c)}
cache = L.load_cache()

rows = []
for r in cand:
    aid = r.get("alpha")
    if not aid:
        continue
    s = cache.get(aid)
    if not s:
        s = L.fetch_pnl(c, aid)
        if s:
            cache[aid] = s
            L.save_cache(cache)
    if not s:
        continue
    tgt = L.to_returns(s)
    best = 0.0
    for other, ser in cache.items():
        if other == aid or other not in subs:
            continue
        v = L.corr(tgt, L.to_returns(ser))
        if v is not None and v > best:
            best = v
    rows.append({"a": aid, "sh": r.get("sharpe"), "fi": r.get("fitness"),
                 "tv": r.get("turnover"), "sc": best, "note": r.get("note", "")})

rows.sort(key=lambda r: r["sc"])
(pathlib.Path("30_runs/quick_sc_rank.json")).write_text(
    json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

ok = [r for r in rows if r["sc"] < 0.70]
print(f"SC < 0.70: {len(ok)} / {len(rows)}")
print(f"{'alpha':<10}{'sh':>6}{'fit':>6}{'tvr':>7}{'SC':>7}  note")
for r in rows[:20]:
    mark = "PASS" if r["sc"] < 0.70 else "    "
    print(f"{r['a']:<10}{r['sh']:>6.2f}{r['fi']:>6.2f}{r['tv']*100:>6.1f}%{mark}{r['sc']:>7.3f}  {r['note'][:36]}")
print("\n→ 30_runs/quick_sc_rank.json")
