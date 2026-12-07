# -*- coding: utf-8 -*-
"""读 RA（Region-Agnostic）父节点 + 三个地区子节点，复现网页那张「Regional Child Alphas」表。

为什么需要
    网页上 RA 父节点会显示三张地区卡片（Sharpe / Turnover / Fitness / Returns），
    但 `GET /alphas/{parent}` 里 **父节点本身什么指标都没有**
    （`is` 只有一条 `REGULAR_SUBMISSION: PENDING`，`themes=null`，`classifications=[]`）。
    那张表是网页用三个 child 的 `is` 字段拼出来的。

    实测对齐（LLKklbW6）：
        网页 USA 0.71 / 45.54% / 0.56 / 28.37%
        API  omaV9w1b  sh=0.71 tvr=0.4554 fit=0.56 ret=0.2837   ← 逐位一致
    ⇒ 所以「RA 指标读不到」是错的，要读 child，不要读 parent。

用法
    ./py.cmd tools/ra_read.py LLKklbW6 O0Wo5Jr7
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def one(c: BrainClient, aid: str) -> dict:
    return c.get(f"{API}/alphas/{aid}").json()


def brief(a: dict) -> dict:
    s = a.get("settings") or {}
    is_ = a.get("is") or {}
    checks = is_.get("checks") or []
    return {
        "region": s.get("region"),
        "universe": s.get("universe"),
        "sharpe": is_.get("sharpe"),
        "turnover": is_.get("turnover"),
        "fitness": is_.get("fitness"),
        "returns": is_.get("returns"),
        "margin": is_.get("margin"),
        "fails": [x["name"] for x in checks if x.get("result") == "FAIL"],
        "warns": [x["name"] for x in checks if x.get("result") == "WARNING"],
        "pends": [x["name"] for x in checks if x.get("result") == "PENDING"],
        # 网页判「children passed submission tests」看的是 REGULAR_SUBMISSION=PASS，
        # 而它依赖 PC/SC 真算出来。PENDING ≠ 通过 —— 2026-11-18 踩过这个坑。
        "reg": next((x.get("result") for x in checks
                     if x.get("name") == "REGULAR_SUBMISSION"), None),
        "status": a.get("status"),
    }


def main(argv=None) -> int:
    ids = argv if argv is not None else sys.argv[1:]
    if not ids:
        sys.exit("用法：ra_read.py <RA父节点id ...>")
    c = BrainClient(); c.login()

    for pid in ids:
        p = one(c, pid)
        s = p.get("settings") or {}
        print("=" * 74)
        print(f"{pid}  {p.get('type')}  {p.get('status')}  "
              f"{s.get('region')}/{s.get('universe')} decay={s.get('decay')} "
              f"neut={s.get('neutralization')} trunc={s.get('truncation')}")
        print("  code:", (p.get("regular") or {}).get("code"))
        kids = p.get("children") or []
        kids = [k.get("id") if isinstance(k, dict) else k for k in kids]
        if not kids:
            print("  （没有 child）")
            continue

        print(f"  {'region':<5} {'universe':<10} {'sh':>6} {'tvr':>8} {'fit':>6} {'ret':>8}  "
              f"{'通过?':<6} FAIL / 待判")
        passed = 0
        unknown = 0
        for kid in kids:
            b = brief(one(c, kid))
            if b["fails"]:
                mark, ok = "❌", False
            elif b["reg"] == "PASS":
                mark, ok = "✅", True
            else:
                mark, ok = "⏳", False
                unknown += 1
            passed += 1 if ok else 0
            tvr = f"{b['turnover']*100:.2f}%" if b["turnover"] is not None else "--"
            detail = ",".join(b["fails"]) or (
                f"REGULAR_SUBMISSION={b['reg']}；待判={','.join(b['pends']) or '-'}")
            print(f"  {str(b['region']):<5} {str(b['universe']):<10} "
                  f"{(b['sharpe'] if b['sharpe'] is not None else 0):>6.2f} {tvr:>8} "
                  f"{(b['fitness'] if b['fitness'] is not None else 0):>6.2f} "
                  f"{(b['returns'] if b['returns'] is not None else 0):>8.2%}  "
                  f"{mark:<6} {detail}")
            print(f"        {kid}  WARN={','.join(b['warns']) or '-'}")

        if unknown:
            print(f"  ⚠ {unknown} 个 child 的 REGULAR_SUBMISSION 还是 PENDING"
                  f" ⇒ 真实通过数未知，必须用 local_sc.py / pc_read.py 补 PC·SC 才能判")
        verdict = "可以提交" if passed >= 2 else "不能提交"
        print(f"  → 通过 {passed}/{len(kids)}；平台要求 ≥2 个 child 通过 ⇒ **{verdict}**")
        print(f"  → 父节点自身指标：{(p.get('is') or {}).get('sharpe')}（null = 网页是拼出来的）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
