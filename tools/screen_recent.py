# -*- coding: utf-8 -*-
"""扫最近的回测结果，按硬指标筛出可直接提交的候选。

用法
    python tools/screen_recent.py                 # 最近 600 条 UNSUBMITTED
    python tools/screen_recent.py --n 1200 --min-sh 1.7
    python tools/screen_recent.py --detail        # 对入围者再拉全套检查项

筛选口径（USA / delay1 / REGULAR）：
    Sharpe >= 1.58 | Fitness >= 1.0 | 换手 15%~30% | 非 QUICK 模式
入围后再看：IS_LADDER / CLUSTER / CONCENTRATED_WEIGHT / SUB_UNIVERSE / 2Y
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def fetch(c: BrainClient, n: int) -> list[dict]:
    out: list[dict] = []
    off = 0
    while len(out) < n:
        r = c._request(
            "GET",
            f"{API}/users/self/alphas",
            params={"limit": 100, "offset": off, "order": "-dateCreated"},
        )
        if not r.text.strip():
            break
        res = r.json().get("results") or []
        if not res:
            break
        out.extend(res)
        off += 100
    return out[:n]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=600)
    ap.add_argument("--min-sh", type=float, default=1.58)
    ap.add_argument("--min-fit", type=float, default=1.0)
    ap.add_argument("--tvr-lo", type=float, default=15.0)
    ap.add_argument("--tvr-hi", type=float, default=30.0)
    ap.add_argument("--detail", action="store_true")
    a = ap.parse_args(argv)

    c = BrainClient()
    c.login()
    rows = fetch(c, a.n)
    print(f"拉到 {len(rows)} 条 alpha")

    cands = []
    for x in rows:
        st = x.get("settings") or {}
        is_ = x.get("is") or {}
        if st.get("region") != "USA":
            continue
        if st.get("simulationMode") == "QUICK":
            continue
        sh, fit, tvr = is_.get("sharpe"), is_.get("fitness"), is_.get("turnover")
        if sh is None or fit is None or tvr is None:
            continue
        if sh < a.min_sh or fit < a.min_fit:
            continue
        pct = tvr * 100
        if not (a.tvr_lo <= pct <= a.tvr_hi):
            continue
        cands.append((sh, x.get("id"), fit, pct, is_.get("margin"), st.get("neutralization"), st.get("decay")))

    cands.sort(reverse=True)
    print(f"\n满足 Sharpe>={a.min_sh} / Fit>={a.min_fit} / 换手 {a.tvr_lo}~{a.tvr_hi}% 的：{len(cands)} 条")
    print("%-10s %-6s %-6s %-7s %-8s %-14s %s" % ("alpha", "Sh", "Fit", "TVR%", "margin", "neut", "decay"))
    for sh, aid, fit, pct, mg, neut, dec in cands:
        print("%-10s %-6s %-6s %-7.2f %-8s %-14s %s" % (
            aid, sh, fit, pct, round(mg * 10000, 2) if mg else None, neut, dec))

    if a.detail and cands:
        print("\n--- 入围者全套检查项 ---")
        for sh, aid, *_ in cands:
            d = c.get_alpha_details(aid)
            is_ = d.get("is") or {}
            ch = is_.get("checks") or []
            fails = [(x["name"], x.get("value"), x.get("limit")) for x in ch if x.get("result") == "FAIL"]
            g = lambda n: [(x.get("value"), x.get("limit")) for x in ch if x["name"] == n][:1]
            code = (d.get("regular") or {}).get("code") or ""
            print("\n%s  Sh=%s Fit=%s TVR=%s%%" % (aid, is_.get("sharpe"), is_.get("fitness"),
                                                   round((is_.get("turnover") or 0) * 100, 2)))
            print("  ladder=%s cluster=%s sub=%s" % (g("IS_LADDER_SHARPE"), g("CLUSTER_TEST"),
                                                     g("LOW_SUB_UNIVERSE_SHARPE")))
            print("  FAIL=%s" % (fails or "无"))
            print("  %s" % code[:200])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
