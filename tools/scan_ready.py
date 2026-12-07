# -*- coding: utf-8 -*-
"""只读扫描：从全部 UNSUBMITTED alpha 里找「已经能交」的现成货。

为什么不用 screen_sub.py
    screen_sub.py 读的是 `/alphas/{id}/check`。实测该端点会**重置**提交检查，
    把 PROD_CORRELATION 打回 PENDING —— 越查越慢，PC 永远不落地。
    本脚本只读 `/alphas/{id}`（GET 详情），不会触发任何计算。

判定口径
    - 只看 `is.checks`；`WARNING` 不算 FAIL（平台允许 WARNING 提交）。
    - `PENDING` 视为未落地，单独列出，不参与「可交」。
    - `PROD_CORRELATION` 只有 PASS/FAIL 才说明落地；PENDING 就是还没算完。

用法
    python tools/scan_ready.py                 # 默认扫 fit>=1.0 且 Sh>=1.58 的前 80 条
    python tools/scan_ready.py --top 200 --min-fit 0.8
    python tools/scan_ready.py --pc-only       # 只看 PC 已落地的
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
SKIP = {"ALREADY_SUBMITTED"}


def list_alphas(c: BrainClient, want: int) -> list[dict]:
    """按 fitness 降序拉 UNSUBMITTED alpha 列表（列表里就带 sharpe/fitness）。"""
    out, off = [], 0
    while len(out) < want and off < 3000:
        r = c._request(
            "GET",
            f"{API}/users/self/alphas?limit=100&offset={off}"
            f"&order=-is.fitness&status=UNSUBMITTED",
        )
        if r.status_code != 200:
            break
        res = r.json().get("results") or []
        if not res:
            break
        out.extend(res)
        off += 100
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=80)
    ap.add_argument("--min-fit", type=float, default=1.0)
    ap.add_argument("--min-sharpe", type=float, default=1.58)
    ap.add_argument("--pc-only", action="store_true")
    ap.add_argument("--sleep", type=float, default=0.35)
    a = ap.parse_args(argv)

    c = BrainClient()
    c.login()

    rows = list_alphas(c, a.top * 6)
    pre = []
    for r in rows:
        i = r.get("is") or {}
        sh, fit = i.get("sharpe") or 0, i.get("fitness") or 0
        if sh < a.min_sharpe or fit < a.min_fit:
            continue
        pre.append(r)
        if len(pre) >= a.top:
            break
    print(f"列表 {len(rows)} 条 → Sh>={a.min_sharpe} 且 Fit>={a.min_fit} 取 {len(pre)} 条，逐条读详情\n")

    ready, pc_done, pending, bad = [], [], [], []
    for r in pre:
        aid = r.get("id")
        d = c._request("GET", f"{API}/alphas/{aid}")
        if d.status_code != 200:
            bad.append((aid, f"HTTP {d.status_code}"))
            time.sleep(a.sleep)
            continue
        d = d.json()
        i = d.get("is") or {}
        checks = i.get("checks") or []
        if not checks:
            bad.append((aid, "无 checks"))
            time.sleep(a.sleep)
            continue
        names = {x.get("name"): x for x in checks}
        if "ALREADY_SUBMITTED" in names:
            time.sleep(a.sleep)
            continue
        fails = [k for k, v in names.items() if v.get("result") == "FAIL"]
        pends = [k for k, v in names.items() if v.get("result") == "PENDING"]
        pc = names.get("PROD_CORRELATION") or {}
        item = dict(
            aid=aid,
            sh=i.get("sharpe"),
            fit=i.get("fitness"),
            tvr=i.get("turnover"),
            margin=i.get("margin"),
            fails=fails,
            pends=pends,
            pc=pc,
            ds=(d.get("classifications") or [{}]),
            region=(d.get("settings") or {}).get("region"),
            universe=(d.get("settings") or {}).get("universe"),
            neu=(d.get("settings") or {}).get("neutralization"),
        )
        if pc.get("result") in ("PASS", "FAIL"):
            pc_done.append(item)
        if not fails and not pends:
            ready.append(item)
        elif not fails:
            pending.append(item)
        time.sleep(a.sleep)

    def line(x: dict) -> str:
        pc = x["pc"]
        pctxt = ("%s %s" % (pc.get("result"), pc.get("value"))) if pc else "-"
        return (
            f"{x['aid']:10s} Sh{x['sh'] or 0:5.2f} Fit{x['fit'] or 0:5.2f} "
            f"tvr{(x['tvr'] or 0) * 100:5.1f}% m{(x['margin'] or 0) * 1e4:5.1f}bp "
            f"{x['region']}/{x['universe']}/{x['neu']}  PC={pctxt}"
        )

    if ready:
        print(f"=== 全项落地且无 FAIL（{len(ready)} 条）===")
        for x in sorted(ready, key=lambda y: -(y["fit"] or 0)):
            print("  " + line(x))
    if pc_done:
        print(f"\n=== PC 已落地（{len(pc_done)} 条，含 FAIL 的）===")
        for x in sorted(pc_done, key=lambda y: -(y["fit"] or 0)):
            print("  " + line(x) + f"  FAIL={x['fails']}")
    if pending:
        print(f"\n=== 无 FAIL 但还在算（{len(pending)} 条）===")
        for x in sorted(pending, key=lambda y: -(y["fit"] or 0))[:20]:
            print("  " + line(x) + f"  待={x['pends']}")
    if bad:
        print(f"\n读失败 {len(bad)} 条: {bad[:5]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
