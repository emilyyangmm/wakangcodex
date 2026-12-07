"""漏斗：121 条出线 → 基础关（SUbU/2Y/Sharpe/Fitness）→ 本地 SC → 输出待查 PC 名单。"""
import json
import pathlib
import sys

sys.path.insert(0, "tools")
sys.path.insert(0, "lib")
import local_sc as L  # noqa: E402
from brain_client import BrainClient  # noqa: E402

TAG = sys.argv[1] if len(sys.argv) > 1 else "ac_quick"
hits = json.loads(pathlib.Path(f"30_runs/wave_{TAG}/outliers.json")
                  .read_text(encoding="utf-8"))
c = BrainClient(); c.login()

# 1) 基础关
basic = []
for r in hits:
    aid = r.get("alpha")
    if not aid:
        continue
    try:
        d = c.get(f"https://api.worldquantbrain.com/alphas/{aid}").json()
    except Exception:  # noqa: BLE001
        continue
    i = d.get("is") or {}
    ch = {x.get("name"): x for x in (i.get("checks") or [])}
    su = ch.get("LOW_SUB_UNIVERSE_SHARPE") or {}
    ty = ch.get("LOW_2Y_SHARPE") or {}
    ratio = (su.get("value") / su.get("limit")) if (su.get("value") and su.get("limit")) else 0
    if (i.get("sharpe") or 0) < 1.58 or (i.get("fitness") or 0) < 1.0:
        continue
    if ratio < 1.0 or ty.get("result") != "PASS":
        continue
    basic.append({"a": aid, "sh": i.get("sharpe"), "fi": i.get("fitness"),
                  "tv": i.get("turnover"), "ratio": ratio,
                  "2y": ty.get("value"), "note": r.get("note", "")})
print(f"过基础关: {len(basic)} / {len(hits)}")

# 2) 本地 SC
subs = {x.get("id") for x in L.list_submitted(c)}
cache = L.load_cache()
out = []
for r in basic:
    aid = r["a"]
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
    r["sc"] = best
    out.append(r)

out.sort(key=lambda r: r["sc"])
(pathlib.Path(f"30_runs/funnel_{TAG}.json")).write_text(
    json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

sc_ok = [r for r in out if r["sc"] < 0.70]
band = [r for r in sc_ok if 0.15 <= (r["tv"] or 0) <= 0.30]
print(f"SC 过: {len(sc_ok)} / {len(out)}；其中换手在主题区间: {len(band)}")
print()
print(f"{'alpha':<10}{'sh':>6}{'fit':>6}{'tvr':>7}{'SC':>7}{'SUbU':>7}{'2Y':>6}  note")
for r in sc_ok[:20]:
    mark = "✅" if 0.15 <= (r["tv"] or 0) <= 0.30 else "  "
    print(f"{r['a']:<10}{r['sh']:>6.2f}{r['fi']:>6.2f}{(r['tv'] or 0)*100:>6.1f}%{mark}"
          f"{r['sc']:>7.3f}{r['ratio']:>7.2f}{(r['2y'] or 0):>6.2f}  {r['note'][:36]}")
