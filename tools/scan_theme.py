# -*- coding: utf-8 -*-
"""扫描所有已回测的 USA alpha，筛出「可提交 + 命中主题」的候选。

流程
    1. 列表拉全量（用 list 端点自带的 is 指标做初筛，不逐条请求）
    2. 对初筛结果逐条读 /check，记录 SUBU / ladder / theme / PC
    3. 输出 JSON + 控制台摘要

判定口径（REGULAR 可提交）
    Sharpe>=1.58, Fitness>=1.0, 换手 15~30%（主题）, SUBU PASS,
    IS_LADDER PASS（若有）, PROD_CORRELATION < 0.70

用法
    python tools/scan_theme.py --region USA --tvr 0.15,0.30 --out 30_runs/theme_scan.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def fetch_list(c, region: str) -> list[dict]:
    rows, off = [], 0
    while True:
        r = c.get(f"{API}/users/self/alphas",
                  params={"limit": 100, "offset": off, "order": "-dateCreated"})
        if r.status_code != 200:
            break
        page = r.json().get("results", [])
        if not page:
            break
        rows += page
        off += 100
        if len(page) < 100 or off >= 5000:
            break
    return [x for x in rows
            if (x.get("settings") or {}).get("region") == region
            and x.get("type") == "REGULAR"]


def read_check(c, aid: str, tries: int = 6) -> dict | None:
    for i in range(tries):
        r = c.get(f"{API}/alphas/{aid}/check")
        if r.status_code == 200 and r.text.strip().startswith("{"):
            try:
                return r.json()
            except Exception:  # noqa: BLE001
                pass
        time.sleep(4 + i * 6)
    return None


def read_pc(c, aid: str, tries: int = 20) -> float | None:
    for i in range(tries):
        r = c._request("GET", f"{API}/alphas/{aid}/correlations/prod")
        ra = r.headers.get("Retry-After")
        if ra:
            time.sleep(max(min(float(ra), 20.0), 3.0))
            continue
        if r.status_code != 200:
            return None
        if not r.text.strip():
            time.sleep(4.0)
            continue
        try:
            return float(r.json().get("max"))
        except Exception:  # noqa: BLE001
            return None
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="USA")
    ap.add_argument("--tvr", default="0.15,0.30")
    ap.add_argument("--min-sharpe", type=float, default=1.58)
    ap.add_argument("--min-fitness", type=float, default=1.0)
    ap.add_argument("--limit", type=int, default=80, help="最多细查多少条")
    ap.add_argument("--out", default="30_runs/theme_scan.json")
    a = ap.parse_args()

    lo, hi = [float(x) for x in a.tvr.split(",")]
    c = BrainClient(); c.login()
    rows = fetch_list(c, a.region)
    presel = []
    for x in rows:
        i = x.get("is") or {}
        sh, fi, tv = i.get("sharpe"), i.get("fitness"), i.get("turnover")
        if None in (sh, fi, tv):
            continue
        if sh >= a.min_sharpe and fi >= a.min_fitness and lo <= tv <= hi:
            presel.append({"alpha": x["id"], "sharpe": sh, "fitness": fi, "turnover": tv})
    presel.sort(key=lambda r: -r["sharpe"])
    print(f"{a.region} 初筛通过（Sharpe/Fitness/换手）: {len(presel)} 条，细查前 {min(a.limit, len(presel))} 条")

    out = []
    for n, row in enumerate(presel[:a.limit], 1):
        aid = row["alpha"]
        j = read_check(c, aid)
        rec = dict(row)
        if j is None:
            rec["check"] = "unavailable"
            out.append(rec)
            print(f"  [{n}] {aid} check 不可用")
            continue
        checks = {ch.get("name"): ch for ch in (j.get("is") or {}).get("checks") or []}
        themes = [ch for ch in ((j.get("is") or {}).get("checks") or [])
                  if ch.get("name") == "MATCHES_THEMES"]
        def val(name):
            ch = checks.get(name) or {}
            return ch.get("result"), ch.get("value"), ch.get("limit")
        subu = val("LOW_SUB_UNIVERSE_SHARPE")
        lad = val("IS_LADDER_SHARPE")
        theme_pass = any(t.get("result") == "PASS" for t in themes)
        fails = [ch.get("name") for ch in checks.values()
                 if ch.get("result") == "FAIL"]
        rec.update({
            "subu": subu[0], "subu_val": subu[1], "subu_limit": subu[2],
            "ladder": lad[0], "theme": "PASS" if theme_pass else "NO",
            "fails": fails,
        })
        # 只有 SUBU/LADDER 都过、主题命中，才值得花时间读 PC
        ok = (subu[0] != "FAIL" and lad[0] != "FAIL" and theme_pass)
        if ok:
            rec["pc"] = read_pc(c, aid)
        out.append(rec)
        print(f"  [{n}] {aid} sh={row['sharpe']:.2f} subu={subu[0]}:{subu[1]}"
              f" ladder={lad[0]} theme={'PASS' if theme_pass else 'NO'}"
              f" pc={rec.get('pc')} fails={fails[:3]}")

    p = ROOT / a.out
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    ready = [r for r in out if r.get("subu") != "FAIL"
             and r.get("ladder") != "FAIL" and r.get("theme") == "PASS"
             and (r.get("pc") is not None and r["pc"] < 0.70)]
    print(f"\n✅ 完全可交（SUBU/LADDER/主题/PC 全过）: {len(ready)} 条")
    for r in ready:
        print(f"   {r['alpha']} sh={r['sharpe']:.2f} fit={r['fitness']:.2f}"
              f" tvr={r['turnover']*100:.1f}% pc={r['pc']:.4f}")
    print(f"→ {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
