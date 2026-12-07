# -*- coding: utf-8 -*-
"""扫全部批次的 results.json，找出「无 FAIL + 换手在主题区间 + Sharpe 达标」的候选。

为什么需要它
    批次一多，人工翻 results.json 会漏。这个脚本把「已经满足硬条件」的 alpha 一次列全，
    避免重复发模拟、也避免把好条埋在第 20 个文件里。

用法
    python tools/scan_results.py
    python tools/scan_results.py --tvr 0.16,0.30 --min-sharpe 1.58
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tvr", default="0.16,0.30")
    ap.add_argument("--min-sharpe", type=float, default=1.58)
    ap.add_argument("--min-fitness", type=float, default=0.0)
    a = ap.parse_args(argv)
    lo, hi = [float(x) for x in a.tvr.split(",")]

    out = []
    for f in sorted((ROOT / "30_runs").glob("*/results.json")):
        try:
            rows = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for r in rows:
            ch = {c.get("name"): c for c in (r.get("checks") or [])}
            g = lambda n: (ch.get(n) or {}).get("value")  # noqa: E731
            sh, fit, tvr = r.get("sharpe") or 0, r.get("fitness") or 0, r.get("tvr") or 0
            if sh < a.min_sharpe or fit < a.min_fitness:
                continue
            if not (lo <= tvr <= hi):
                continue
            if r.get("fails"):
                continue
            out.append({
                "sh": sh, "fit": fit, "tvr": tvr, "batch": f.parent.name,
                "tag": r.get("tag"), "aid": r.get("alpha_id"),
                "ladder": g("IS_LADDER_SHARPE"), "subu": g("LOW_SUB_UNIVERSE_SHARPE"),
                "expr": (r.get("expr") or "")[:70],
            })

    out.sort(key=lambda x: -x["sh"])
    if not out:
        print(f"没有满足条件的结果（sh>={a.min_sharpe} / tvr {lo}~{hi} / 无 FAIL）")
        return 1

    print(f"{'sh':>6}{'fit':>6}{'tvr':>7}  {'batch':<9}{'tag':<5}{'alpha':<10}{'ladder':>7}{'subu':>6}")
    for o in out:
        print(f"{o['sh']:>6.2f}{o['fit']:>6.2f}{o['tvr']:>7.3f}  {o['batch']:<9}{str(o['tag']):<5}"
              f"{str(o['aid']):<10}{str(o['ladder']):>7}{str(o['subu']):>6}")
    print(f"\n共 {len(out)} 条候选（无 FAIL + Sharpe>={a.min_sharpe} + 换手 {lo}~{hi}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
