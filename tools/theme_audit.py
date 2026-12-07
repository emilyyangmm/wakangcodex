# -*- coding: utf-8 -*-
"""按「换手带 + 主题命中」审计已有结果，回答三个数。

口径
    有效回测   = 本地 results.jsonl 里有 sharpe / fitness / turnover 的记录
    换手带内   = 0.15 <= turnover <= 0.30（USA/D1 turnover 15...30% Theme 的硬条件）
    主题命中   = 平台 MATCHES_THEMES 的 themes 数组非空

为什么 value 读不到主题
    检查项里 `value` 恒为 None，主题名在 `themes` 数组：
        {"result":"PASS","themes":[{"id":"Qy2rjZy","multiplier":2.0,
          "name":"USA/D1 turnover 15...30% Theme"}],"multiplier":3.05}
    模拟阶段平台不算主题，只有 alpha 详情的 checks 才带。

用法
    python tools/theme_audit.py --band-only
    python tools/theme_audit.py --top 30
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def load_rows() -> list[dict]:
    rows = []
    for fp in glob.glob(str(ROOT / "30_runs" / "*" / "results.jsonl")):
        batch = os.path.basename(os.path.dirname(fp))
        if batch.startswith("wave_"):
            continue
        for ln in open(fp, encoding="utf-8"):
            if not ln.strip():
                continue
            try:
                r = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            r["batch"] = batch
            rows.append(r)
    return rows


def fetch_themes(c: BrainClient, aid: str, gap: float) -> dict | None:
    for attempt in range(5):
        r = c._request("GET", f"{API}/alphas/{aid}")
        if r.status_code == 200:
            time.sleep(gap)
            try:
                d = r.json()
            except Exception:  # noqa: BLE001
                return None
            checks = (d.get("is") or {}).get("checks") or []
            # 同一 alpha 可能有多条 MATCHES_THEMES（PASS 的 USA 主题 + PENDING 的 GLB 主题），
            # 用 dict 会互相覆盖，必须按 result 过滤后合并。
            names, mult = [], None
            for x in checks:
                if x.get("name") != "MATCHES_THEMES" or x.get("result") != "PASS":
                    continue
                names += [t.get("name") for t in (x.get("themes") or []) if t.get("name")]
                if x.get("multiplier"):
                    mult = x["multiplier"]
            return {"themes": names, "theme_mult": mult,
                    "themes_result": "PASS" if names else None}
        if r.status_code == 429:
            ra = r.headers.get("Retry-After")
            wait = float(ra) if ra else 30.0
            print(f"  429 退避 {min(wait, 120):.0f}s")
            time.sleep(min(wait, 120))
            continue
        time.sleep(3 + attempt * 2)
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--band-only", action="store_true")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--gap", type=float, default=0.6)
    ap.add_argument("--cache", default="30_runs/_themes.json")
    a = ap.parse_args(argv)

    rows = load_rows()
    valid = [r for r in rows if r.get("sharpe") is not None
             and r.get("fitness") is not None and r.get("turnover") is not None]
    band = [r for r in valid if 0.15 <= r["turnover"] <= 0.30]

    print(f"有效回测数 = {len(valid)}（批次 {len({r['batch'] for r in valid})} 个）")
    print(f"换手 15%~30% = {len(band)}")

    cache_path = ROOT / a.cache
    cache: dict = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            cache = {}

    targets = band if a.band_only else [r for r in valid if r["sharpe"] >= 1.0]
    c = BrainClient()
    c.login()
    todo = [r for r in targets if r["alpha"] not in cache]
    print(f"待查主题 {len(todo)} 条（已缓存 {len(targets) - len(todo)}）")
    for i, r in enumerate(todo, 1):
        got = fetch_themes(c, r["alpha"], a.gap)
        if got:
            cache[r["alpha"]] = got
            cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
        if i % 10 == 0:
            print(f"  {i}/{len(todo)} ...")

    hit = []
    for r in targets:
        th = cache.get(r["alpha"]) or {}
        names = th.get("themes") or []
        if names:
            hit.append({**r, "themes": names, "theme_mult": th.get("theme_mult")})

    print(f"\n实际命中主题 = {len(hit)} 条（在已查的 {len(targets)} 条里）")
    print(f"\n{'alpha':<10}{'batch':<10}{'Sh':>6}{'Fit':>6}{'TVR':>7}{'倍数':>6}  主题")
    for r in sorted(hit, key=lambda x: -(x.get("theme_mult") or 0))[: a.top]:
        print(f"{r['alpha']:<10}{r['batch']:<10}{r['sharpe']:>6.2f}{r['fitness']:>6.2f}"
              f"{r['turnover']*100:>6.1f}%{str(r.get('theme_mult')):>6}  "
              f"{', '.join(r['themes'])[:56]}")

    in_band_hit = [r for r in hit if 0.15 <= r["turnover"] <= 0.30]
    print(f"\n换手带内且命中主题 = {len(in_band_hit)} 条")
    for r in sorted(in_band_hit, key=lambda x: -x["sharpe"]):
        print(f"  {r['alpha']}  Sh={r['sharpe']:.2f} Fit={r['fitness']:.2f} "
              f"TVR={r['turnover']*100:.1f}%  ×{r.get('theme_mult')}  {r['themes'][0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
