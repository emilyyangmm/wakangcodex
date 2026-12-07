# -*- coding: utf-8 -*-
"""提交前预测 PROD_CORRELATION —— 不用花提交名额。

原理
    平台有个只读接口 `/alphas/{id}/correlations/prod`，返回结构：
        {"schema": ..., "records": [[lo, hi, count], ...20 个桶], "max": 0.7323, "min": -0.5689}
    **未提交的 alpha 也能读**，所以可以零成本预筛。

    🔴 2026-11-25 升级：`max` / `min` 是**精确值**，不是桶级估计。
       实测 `ZYXPxmGx` max=0.7323（桶 [0.7,0.8] 只有 2 条）；
            `6XGm1AOE` max=0.7580（同桶 2 条）。
       桶一样但精确值差 0.026 ⇒ 之前用桶判「必然 FAIL」太粗，现在直接读 max。
       校准：`P0MpLXJw` 桶 [0.8,0.9] 1 条 → 平台终审 PC 实测 0.8273，与 max 同量级。

判定
    PROD_CORRELATION 门槛 0.7：
      max(|max|, |min|) <= 0.70  → PASS
      否则 FAIL，**但有逃生门**：平台文案是
        「Prod correlation X is above cutoff of 0.7 **and Sharpe not better by 10.0% or more**」
      ⇒ 相关 0.73 但 Sharpe 比对手强 10% 以上也能过。本工具只报相关，Sharpe 要自己看。

用法
    python tools/pc_scan.py ZYXPxmGx 6XGm1AOE
    python tools/pc_scan.py --pool 30_runs/_rescue_pool.json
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
CUTOFF = 0.7


def hist(c: BrainClient, aid: str, retries: int = 6, wait: float = 15.0) -> dict | None:
    """返回整个响应 dict（含 records / max / min）；取不到返回 None。

    直方图是按需计算的：第一次请求常常返回 200 + 空 body，平台在后台算。
    实测等一轮（15s 左右）再取就有了，所以要重试，不能只打一次。
    """
    for i in range(retries):
        r = c._request("GET", f"{API}/alphas/{aid}/correlations/prod")
        if r.status_code == 200 and r.content:
            try:
                d = json.loads(r.content.decode("utf-8"))
            except Exception:  # noqa: BLE001
                d = {}
            if d.get("records"):
                return d
        if i < retries - 1:
            time.sleep(wait)
    return None


def top_bucket(recs: list[list]) -> tuple[float, float, int] | None:
    """最高非空桶（按 |相关系数| 最大）。"""
    nz = [r for r in recs if (r[2] or 0) > 0]
    if not nz:
        return None
    nz.sort(key=lambda r: -max(abs(r[0]), abs(r[1])))
    lo, hi, n = nz[0]
    return lo, hi, n


def scan_one(c: BrainClient, aid: str) -> dict | None:
    d = hist(c, aid)
    if not d:
        return None
    recs = d.get("records") or []
    tb = top_bucket(recs)
    lo, hi, n = tb if tb else (0.0, 0.0, 0)
    mx = d.get("max")
    mn = d.get("min")
    worst = max(abs(mx or 0), abs(mn or 0))
    return dict(alpha=aid, lo=lo, hi=hi, n=n, max=mx, min=mn, worst=worst,
                verdict="✅ PASS" if worst <= CUTOFF else "❌ FAIL")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--pool", help="从 json 列表文件读 id（取 alpha/id 字段）")
    ap.add_argument("--sleep", type=float, default=0.6)
    a = ap.parse_args(argv)

    ids = list(a.ids)
    if a.pool:
        rows = json.loads(Path(a.pool).read_text(encoding="utf-8"))
        for r in rows:
            v = (r.get("alpha") or r.get("id")) if isinstance(r, dict) else r
            if v:
                ids.append(v)
    if not ids:
        print("没给 alpha id")
        return 2

    c = BrainClient()
    c.login()

    out = []
    print(f"{'alpha':10s} {'max':>8s} {'min':>8s} {'桶':>15s} {'条':>4s}  判定")
    for aid in ids:
        r = scan_one(c, aid)
        if not r:
            print(f"{aid:10s} {'取不到':>8s}")
            time.sleep(a.sleep)
            continue
        print(f"{r['alpha']:10s} {r['max']:8.4f} {r['min']:8.4f} "
              f"[{r['lo']:+.1f},{r['hi']:+.1f}] {r['n']:4d}  {r['verdict']}")
        out.append(r)
        time.sleep(a.sleep)

    ok = [x for x in out if x["verdict"].startswith("✅")]
    print(f"\nPC 可能过：{len(ok)} / {len(out)}")
    for x in sorted(out, key=lambda y: y["worst"]):
        print(f"  {x['alpha']:10s} worst={x['worst']:.4f}  {'OK' if x['worst'] <= CUTOFF else 'FAIL'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
