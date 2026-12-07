# -*- coding: utf-8 -*-
"""批量读 SUBU（Sub-universe Sharpe）与门槛，算比值。

为什么需要
    实测 8 条样本反推：**SUBU 门槛 = Sharpe × 0.433**（0.4312~0.4341，误差 <0.3%）。
    所以「冲 Sharpe」会等比例抬门槛，真正的目标函数是 **SUBU/Sharpe 比值 ≥ 0.433**。
    这个比值在 `GET /alphas/{id}` 的 is.checks 里就有，不需要单独打 /check。

用法
    python tools/subu.py <alpha_id> [<alpha_id> ...]
    python tools/subu.py --tag us288_a          # 读 30_runs/<tag>/alpha_ids.json 全部
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

THRESH = 0.433  # SUBU 门槛 / Sharpe


def read_one(c: BrainClient, aid: str) -> dict:
    j = c._request("GET", f"https://api.worldquantbrain.com/alphas/{aid}").json()
    isn = j.get("is") or {}
    sh = isn.get("sharpe")
    subu = lim = None
    for ch in isn.get("checks") or []:
        if ch.get("name") == "LOW_SUB_UNIVERSE_SHARPE":
            subu, lim = ch.get("value"), ch.get("limit")
    ratio = (subu / sh) if (subu is not None and sh) else None
    return {"alpha": aid, "sharpe": sh, "fitness": isn.get("fitness"),
            "turnover": isn.get("turnover"), "subu": subu, "limit": lim, "ratio": ratio}


def main() -> int:
    ids: list[str] = []
    args = sys.argv[1:]
    if args and args[0] == "--tag":
        tag = args[1]
        p = ROOT / "30_runs" / tag / "alpha_ids.json"
        ids = json.loads(p.read_text(encoding="utf-8"))
    else:
        ids = args
    if not ids:
        print("用法: subu.py <id...> | --tag <tag>")
        return 2
    c = BrainClient(); c.login()
    rows = [read_one(c, a) for a in ids]
    print(f"{'alpha':10s} {'sh':>6} {'subu':>6} {'limit':>6} {'ratio':>7} {'需要':>6} 判定")
    for r in rows:
        ok = "PASS" if (r["ratio"] is not None and r["ratio"] >= THRESH) else "FAIL"
        print(f"{r['alpha']:10s} {str(r['sharpe']):>6} {str(r['subu']):>6} {str(r['limit']):>6} "
              f"{r['ratio']:7.4f} {THRESH:6.3f} {ok}" if r["ratio"] is not None
              else f"{r['alpha']:10s} {str(r['sharpe']):>6} {'-':>6} {'-':>6} {'-':>7} {THRESH:6.3f} 无SUBU")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
