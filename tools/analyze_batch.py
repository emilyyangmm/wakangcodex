"""单批次分析器：只读 results.jsonl + GET 平台，不占回测槽位。

输出：出线 → 基础关（SUbU/2Y/Ladder/Theme）→ 本地 SC → 短名单
用法：python tools/analyze_batch.py all_p01
"""
import json
import pathlib
import sys
import time

sys.path.insert(0, "tools")
sys.path.insert(0, "lib")
import local_sc as L  # noqa: E402
from brain_client import BrainClient  # noqa: E402

tag = sys.argv[1] if len(sys.argv) > 1 else "all_p01"
p = pathlib.Path(f"30_runs/wave_{tag}/results.jsonl")
if not p.exists():
    print(f"{tag}: 无结果文件")
    raise SystemExit(0)

recs = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
ok = [r for r in recs if r.get("status") == "OK"]
hits = [r for r in ok if (r.get("sharpe") or 0) >= 1.58 and (r.get("fitness") or 0) >= 1.0]
band = [r for r in hits if 0.15 <= (r.get("turnover") or 0) <= 0.30]
print(f"{tag}: {len(recs)}/1000 已跑 | 出线 {len(hits)} | 主题区间 {len(band)}")
if not hits:
    raise SystemExit(0)

c = BrainClient(); c.login()
subs = {x.get("id") for x in L.list_submitted(c)}
cache = L.load_cache()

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
    th = ch.get("MATCHES_THEMES") or {}
    ratio = (su.get("value") / su.get("limit")) if (su.get("value") and su.get("limit")) else 0
    rows.append({"a": aid, "sh": i.get("sharpe"), "fi": i.get("fitness"),
                 "tv": i.get("turnover"), "subu": ratio,
                 "2y": ty.get("result"), "theme": th.get("result"),
                 "note": r.get("note", "")})

# 基础关
basic = [r for r in rows if r["subu"] >= 1.0 and r["2y"] == "PASS"]
print(f"过基础关（SUbU≥1 且 2Y PASS）: {len(basic)} / {len(rows)}")

# SC
for r in basic:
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

basic.sort(key=lambda r: r.get("sc", 1.0))
print(f"\n{'alpha':<10}{'sh':>6}{'fit':>6}{'tvr':>7}{'SUbU':>6}{'SC':>7}  note")
for r in basic[:15]:
    mark = "PASS" if r.get("sc", 1) < 0.70 else "    "
    print(f"{r['a']:<10}{r['sh']:>6.2f}{r['fi']:>6.2f}{r['tv']*100:>6.1f}%{r['subu']:>6.2f}"
          f"{mark}{r.get('sc', 0):>7.3f}  {r['note'][:34]}")

short = [r for r in basic if r.get("sc", 1) < 0.70]
pathlib.Path(f"30_runs/short_{tag}.json").write_text(
    json.dumps(short, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\nSC<0.70 短名单: {len(short)} 条 → 30_runs/short_{tag}.json")

# 如果短名单非空，生成 FULL 批次
if short:
    B = {
        "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
        "decay": 8, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
        "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
        "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
        "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
        "simulationMode": "FULL",
    }
    cases, seen = [], set()
    for r in short[:12]:
        d = c.get(f"https://api.worldquantbrain.com/alphas/{r['a']}").json()
        code = (d.get("regular") or {}).get("code", "")
        if not code or code in seen:
            continue
        seen.add(code)
        cases.append({"tag": f"F{len(cases)+1}", "dataset": "mixed",
                      "fields": [], "expr": code,
                      "note": f"FULL of {r['a']} sh={r['sh']:.2f} sc={r['sc']:.3f}"})
    if cases:
        ftag = f"full_{tag}"
        spec = {"tag": ftag, "research_id": "R20261120_007", "created": "2026-11-20",
                "theme": "full_verify", "region": "USA", "universe": "TOP3000",
                "delay": 1, "allow_same_expr": True, "strict_single_dataset": True,
                "settings": B, "fields": [], "cases": cases,
                "target": {"channel": "REGULAR", "sharpe_min": 1.58,
                           "fitness_min": 1.0, "tvr_range": [0.15, 0.30]},
                "stop_rules": ["FULL 复核短名单"]}
        pathlib.Path(f"20_batches/{ftag}.json").write_text(
            json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"→ 已生成 FULL 批次 20_batches/{ftag}.json（{len(cases)} 条）")
