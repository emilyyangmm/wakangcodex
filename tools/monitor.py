"""自动分析监视器：每 200 条结果自动跑一次漏斗，结论追加到 30_runs/analysis.md。

只读 + GET，不占回测槽位，可与回测并行。
用法：python tools/monitor.py
"""
import json
import pathlib
import sys
import time

sys.path.insert(0, "tools")
sys.path.insert(0, "lib")
import local_sc as L  # noqa: E402
from brain_client import BrainClient  # noqa: E402

ROOT = pathlib.Path(".")
QUEUE = json.loads((ROOT / "30_runs" / "all_queue.json").read_text(encoding="utf-8"))
OUT = ROOT / "30_runs" / "analysis.md"
STATE = ROOT / "30_runs" / ".monitor_state.json"

state = {}
if STATE.exists():
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        state = {}

c = None
subs = None
cache = None


def ensure_client():
    global c, subs, cache
    if c is None:
        c = BrainClient(); c.login()
        subs = {x.get("id") for x in L.list_submitted(c)}
        cache = L.load_cache()


def log(msg: str):
    with OUT.open("a", encoding="utf-8") as f:
        f.write(msg + "\n")
    print(msg)


if not OUT.exists():
    OUT.write_text("# 遍历实时分析\n\n", encoding="utf-8")

while True:
    progressed = False
    for tag in QUEUE:
        p = ROOT / "30_runs" / f"wave_{tag}" / "results.jsonl"
        if not p.exists():
            continue
        recs = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        n = len(recs)
        mark = state.get(tag, 0)
        if n - mark < 200:
            continue
        state[tag] = n
        progressed = True

        ok = [r for r in recs if r.get("status") == "OK"]
        hits = [r for r in ok if (r.get("sharpe") or 0) >= 1.58 and (r.get("fitness") or 0) >= 1.0]
        band = [r for r in hits if 0.15 <= (r.get("turnover") or 0) <= 0.30]
        log(f"\n## {tag} @ {time.strftime('%H:%M:%S')} — {n} 条")
        log(f"- 成功 {len(ok)}，出线 {len(hits)}，主题区间 {len(band)}")
        if not hits:
            continue

        ensure_client()
        rows = []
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
            ratio = ((su.get("value") / su.get("limit"))
                     if (su.get("value") and su.get("limit")) else 0)
            if ratio < 1.0 or ty.get("result") != "PASS":
                continue
            rows.append({"a": aid, "sh": i.get("sharpe"), "fi": i.get("fitness"),
                         "tv": i.get("turnover"), "subu": ratio, "note": r.get("note", "")})

        for r in rows:
            s = cache.get(r["a"])
            if not s:
                s = L.fetch_pnl(c, r["a"])
                if s:
                    cache[r["a"]] = s
                    L.save_cache(cache)
            best = 0.0
            if s:
                tgt = L.to_returns(s)
                for other, ser in cache.items():
                    if other == r["a"] or other not in subs:
                        continue
                    v = L.corr(tgt, L.to_returns(ser))
                    if v is not None and v > best:
                        best = v
            r["sc"] = best

        rows.sort(key=lambda r: r.get("sc", 1.0))
        log(f"- 过基础关 {len(rows)}")
        for r in rows[:10]:
            log(f"  - `{r['a']}` sh={r['sh']:.2f} fit={r['fi']:.2f} tvr={r['tv']*100:.1f}% "
                f"SUbU={r['subu']:.2f} SC={r.get('sc', 0):.3f} "
                f"{'✅SC过' if r.get('sc', 1) < 0.70 else ''} {r['note'][:30]}")

        done_tags = {t for t in QUEUE if (ROOT / "30_runs" / f"wave_{t}" / "results.jsonl").exists()
                     and len([1 for x in (ROOT / "30_runs" / f"wave_{t}" / "results.jsonl")
                              .read_text(encoding="utf-8").splitlines() if x.strip()]) >= 1000}
        if len(done_tags) == len(QUEUE):
            log("\n**全队列完成**")
            STATE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            raise SystemExit(0)

    STATE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    time.sleep(180 if progressed else 300)
