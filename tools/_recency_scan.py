# -*- coding: utf-8 -*-
"""只读：把回测器今天判 NO_SEED 的一阶 alpha 拉逐年 Sharpe，看有没有「近期活着但全期弱」被误杀。

为什么
    SEED_QUICK=(1.2,0.6) 只比全期 Sharpe。而全期 Sharpe 被 2014-2018 严重抬高
    （实测 A1xA3XpX 逐年 4.69→3.38→2.87→1.61→2.58→1.71→0.06→2.30→0.77→-1.01，单调衰减）。
    所以全期 1.11 的字段可能近期很强，全期 1.5 的可能近期已死。
    本脚本不投任何模拟，只读平台已有结果。
用法（项目根目录）
    .\\py.cmd tools\\_recency_scan.py [run_name]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib")); sys.path.insert(0, str(ROOT / "tools"))
from brain_client import BrainClient  # noqa: E402
import read_candidates as rc  # noqa: E402

API = rc.API
NAME = sys.argv[1] if len(sys.argv) > 1 else "usa_d1_ra"
RES = ROOT / "30_runs" / f"wave_sm_{NAME}" / "results.jsonl"


def get_ready(c, url, tries=12):
    for i in range(tries):
        r = c._request("GET", url)
        ra = r.headers.get("Retry-After")
        if ra:
            time.sleep(max(min(float(ra), 20.0), 2.0 + i)); continue
        if r.status_code == 200 and (r.text or "").strip():
            try:
                return r.json()
            except ValueError:
                return None
        if r.status_code == 401:
            c.login(); continue
        if r.status_code != 200:
            return None
        time.sleep(3)
    return None


def main():
    rows = [json.loads(l) for l in RES.read_text(encoding="utf-8").splitlines() if l.strip()]
    first = [r for r in rows if r.get("stage") == "FIRST" and r.get("status") == "OK" and r.get("alpha")]
    best = {}
    for r in first:
        k = r["tag"]
        if k not in best or abs(r.get("sharpe") or 0) > abs(best[k].get("sharpe") or 0):
            best[k] = r
    print(f"一阶有效 {len(first)} 条，覆盖 {len(best)} 个族；逐族取 |Sh| 最大的一条读逐年\n")
    c = BrainClient(); c.login()
    out = []
    for tag, r in sorted(best.items()):
        y = get_ready(c, f"{API}/alphas/{r['alpha']}/recordsets/yearly-stats") or {}
        yi, si = rc.column(y, "year"), rc.column(y, "sharpe")
        series = [(int(x[yi]), x[si]) for x in (y.get("records") or []) if yi is not None and x[si] is not None]
        recent = [s for yr, s in series if yr >= 2022]
        rec2 = round(sum(recent) / len(recent), 2) if recent else None
        out.append((tag, r["alpha"], r.get("sharpe"), r.get("fitness"), rec2, series))
        print(f"{tag} {r['alpha']} 全期Sh={r.get('sharpe')} Fit={r.get('fitness')} "
              f"近两年均值={rec2}  " + " ".join(f"{yr}:{s}" for yr, s in series))
    print("\n=== 按近两年均值排序（候选：近期强但全期弱）===")
    for tag, a, sh, fit, rec2, _ in sorted(out, key=lambda x: (x[4] is None, -(x[4] or 0))):
        print(f"  {tag} {a}  近两年={rec2}  全期={sh}")
    dst = ROOT / "40_analysis" / f"recency_scan_{NAME}.json"
    dst.write_text(json.dumps([{"tag": t, "alpha": a, "sharpe": s, "fitness": f, "recent2y": rc2,
                                "yearly": ser} for t, a, s, f, rc2, ser in out],
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {dst}")


if __name__ == "__main__":
    main()
