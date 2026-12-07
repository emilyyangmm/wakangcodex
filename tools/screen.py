# -*- coding: utf-8 -*-
"""把批量结果按提交门槛筛一遍，并可直接生成 FULL 复核批次。

用法：
    python tools/screen.py bulk02                  # 只看排名
    python tools/screen.py bulk02 --full us372 --top 12   # 生成 FULL 复核批次

门槛（foundation/gates.py）：Sharpe>=1.58, Fitness>=1.0, 换手 15%~30%（主题带）
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SH_MIN = 1.58
FIT_MIN = 1.0
TVR_LO, TVR_HI = 0.15, 0.30


def load(tag):
    b = json.loads((ROOT / "20_batches" / f"{tag}.json").read_text(encoding="utf-8"))
    rpath = ROOT / "30_runs" / tag / "results.json"
    ipath = ROOT / "30_runs" / tag / "alpha_ids.json"
    if not rpath.exists():
        return b, [], {}
    rows = json.loads(rpath.read_text(encoding="utf-8"))
    ids = json.loads(ipath.read_text(encoding="utf-8")) if ipath.exists() else []
    res = {x["alpha"]: x for x in rows if x.get("alpha")}
    by_alpha = {}
    for case, aid in zip(b["cases"], ids):
        by_alpha[aid] = case
    return b, rows, by_alpha


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--full", help="生成 FULL 复核批次的 tag")
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--relax", action="store_true", help="换手放宽到 10%~70%")
    a = ap.parse_args(argv)

    b, rows, by_alpha = load(a.tag)
    lo, hi = (0.10, 0.70) if a.relax else (TVR_LO, TVR_HI)
    ok = []
    for r in rows:
        sh = r.get("sharpe") or 0
        fit = r.get("fitness") or 0
        tvr = r.get("turnover") or 0
        if sh >= SH_MIN and fit >= FIT_MIN and lo <= tvr <= hi:
            ok.append(r)
    ok.sort(key=lambda x: -(x.get("fitness") or 0))

    print(f"{a.tag}: 已完成 {len(rows)} / 计划 {len(b['cases'])}；"
          f"过线（Sh>={SH_MIN} Fit>={FIT_MIN} TVR {lo:.0%}~{hi:.0%}）{len(ok)} 条\n")
    print(f"{'alpha':10s} {'Sh':>5s} {'Fit':>5s} {'TVR':>7s}  表达式")
    for r in ok[: a.top]:
        c = by_alpha.get(r["alpha"], {})
        print(f"{r['alpha']:10s} {r.get('sharpe',0):5.2f} {r.get('fitness',0):5.2f} "
              f"{(r.get('turnover') or 0)*100:6.1f}%  {(c.get('expr') or '')[:96]}")

    if not a.full or not ok:
        return

    cases = []
    for r in ok[: a.top]:
        c = by_alpha.get(r["alpha"])
        if not c:
            continue
        cases.append({"tag": c["tag"], "expr": c["expr"], "settings": {},
                      "note": (c.get("note") or "") + f" | QUICK sh={r.get('sharpe'):.2f}"})
    payload = dict(b)
    payload["tag"] = a.full
    payload["research_id"] = f"R20261120_{a.full}"
    payload["note"] = f"FULL 复核 {len(cases)} 条，来自 {a.tag}"
    payload["settings"] = dict(b["settings"])
    payload["settings"]["simulationMode"] = "FULL"
    payload["cases"] = cases
    out = ROOT / "20_batches" / f"{a.full}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n写入 {out}：{len(cases)} 条 FULL 复核")


if __name__ == "__main__":
    main()
