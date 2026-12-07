# -*- coding: utf-8 -*-
"""按「真实能不能交」筛面板候选 —— 面板只看 Sharpe/Fitness，这里补上 sub-universe 与 PC。

面板的 `/api/results` 有 714 行，但它的筛选条件只有 Sharpe 和 Fitness。
实测四条：YPaoVd3W / zqdkg1VX / 6XMJ8wbE 在面板上都算「有信号」，
实际全部卡在 sub-universe 或 fitness —— 面板的「有信号」不等于「能交」。

本脚本做三件事
1. 从面板接口取全部结果，按 Fitness 降序，只留 fit >= 1.0 且 Sharpe >= 1.58；
2. 对每条读 `/alphas/{id}/check`，取 LOW_SUB_UNIVERSE_SHARPE 的 result/value/limit；
3. 算 sub 比值 = sub 值 / Sharpe，与门槛 0.433 比，输出「已过 / 未过 / 未算」。

为什么要算比值而不是只看 PASS/FAIL
    门槛本身就是 0.433×Sharpe，所以 PASS/FAIL 已经内含比值判断。
    但比值能告诉你「差多远」，以及同一字段不同变体之间哪个更接近 —— 这是选下一步方向的依据。
    实测：YPaoVd3W 0.248 / zqdkg1VX 0.343 / LLKQdd82 0.514 / 9qlnn9Qo 0.565。
    规律是 **Sharpe 越高，比值越低**，因为高 Sharpe 来自小盘。

用法
    python tools/screen_sub.py                 # 前 20 条
    python tools/screen_sub.py --top 40
    python tools/screen_sub.py --all-fail      # 连没过的也列出来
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
PANEL = "http://127.0.0.1:8766"


def panel_rows() -> list[dict]:
    import requests
    r = requests.get(f"{PANEL}/api/results", timeout=90)
    r.raise_for_status()
    return (r.json() or {}).get("rows") or []


def read_check(c: BrainClient, aid: str) -> dict | None:
    """读一条 alpha 的 /check。返回 None 表示平台还在排队（Retry-After）。"""
    r = c._request("GET", f"{API}/alphas/{aid}/check")
    if r.status_code == 429 or not (r.text or "").strip():
        return None
    try:
        return r.json()
    except Exception:  # noqa: BLE001
        return None


def pick(checks: list[dict], name: str):
    for x in checks or []:
        if x.get("name") == name:
            return x
    return {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--min-fit", type=float, default=1.0)
    ap.add_argument("--min-sharpe", type=float, default=1.58)
    ap.add_argument("--all-fail", action="store_true", help="连没过的也列出来")
    ap.add_argument("--sleep", type=float, default=1.5)
    a = ap.parse_args(argv)

    rows = panel_rows()
    # 同一条 alpha 可能在多个批次里重复出现，按 alpha 去重，保留 fitness 最高那条
    best: dict[str, dict] = {}
    for r in rows:
        aid = r.get("alpha")
        if not aid:
            continue
        sh, fit = r.get("sh") or 0, r.get("fit") or 0
        if sh < a.min_sharpe or fit < a.min_fit:
            continue
        if aid not in best or fit > (best[aid].get("fit") or 0):
            best[aid] = r

    cands = sorted(best.values(), key=lambda x: -(x.get("fit") or 0))
    print(f"面板 {len(rows)} 行 → 去重后 fit>={a.min_fit} 且 Sh>={a.min_sharpe} 共 {len(cands)} 条，"
          f"本次查前 {min(a.top, len(cands))} 条\n")

    c = BrainClient()
    c.login()

    passed, failed, pending = [], [], []
    for r in cands[: a.top]:
        aid = r["alpha"]
        j = read_check(c, aid)
        if j is None:
            pending.append(r)
            print(f"  {aid:10s} 排队中")
            time.sleep(a.sleep)
            continue
        checks = j.get("is", {}).get("checks") or []
        sub = pick(checks, "LOW_SUB_UNIVERSE_SHARPE")
        pc = pick(checks, "PROD_CORRELATION")
        fitc = pick(checks, "LOW_FITNESS")
        sh = r.get("sh") or 0
        ratio = (sub.get("value") / sh) if (sub.get("value") and sh) else None
        item = dict(r, sub=sub, pc=pc, fitc=fitc, ratio=ratio)
        if sub.get("result") == "PASS" and fitc.get("result") == "PASS":
            passed.append(item)
        else:
            failed.append(item)
        time.sleep(a.sleep)

    def show(title: str, items: list[dict]) -> None:
        if not items:
            return
        print(f"\n=== {title}（{len(items)} 条）===")
        print(f"{'alpha':10s} {'Fit':>5s} {'Sh':>5s} {'tvr%':>6s} {'sub':>13s} {'比值':>6s} "
              f"{'PC':>12s} {'数据集':18s} 字段")
        for x in sorted(items, key=lambda y: -(y.get("fit") or 0)):
            sub, pc = x["sub"], x["pc"]
            subtxt = ("PASS %.2f/%.2f" % (sub.get("value"), sub.get("limit"))
                      if sub.get("result") == "PASS" else
                      "FAIL %.2f/%.2f" % (sub.get("value"), sub.get("limit"))
                      if sub.get("value") is not None else (sub.get("result") or "-"))
            pctxt = ("%.4f" % pc["value"]) if pc.get("value") is not None else (pc.get("result") or "-")
            ratio = ("%.3f" % x["ratio"]) if x["ratio"] else "-"
            print(f"{x['alpha']:10s} {x.get('fit') or 0:5.2f} {x.get('sh') or 0:5.2f} "
                  f"{(x.get('tvr') or 0)*100:6.1f} {subtxt:>13s} {ratio:>6s} {pctxt:>12s} "
                  f"{(x.get('dataset') or '-')[:18]:18s} {x.get('field') or '-'}")

    show("sub 与 fit 都过 —— 这些才可能直接交", passed)
    if a.all_fail:
        show("未过", failed)
    else:
        print(f"\n未过 {len(failed)} 条（加 --all-fail 看明细）")
    if pending:
        print(f"平台排队中 {len(pending)} 条：" + " ".join(x["alpha"] for x in pending))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
