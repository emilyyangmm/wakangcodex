# -*- coding: utf-8 -*-
"""统计已提交 USA alpha 的 IS_LADDER_SHARPE 分布，判断它到底是不是提交硬门槛。

用法
    python tools/ladder_dist.py            # 全部已提交
    python tools/ladder_dist.py --limit 30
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

SUB = ROOT / "30_runs" / "submitted_alphas.json"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--region", default="USA")
    a = ap.parse_args(argv)

    data = json.loads(SUB.read_text(encoding="utf-8"))
    rows = data if isinstance(data, list) else data.get("alphas", [])
    if a.region:
        rows = [r for r in rows if (r.get("region") or a.region) == a.region]
    if a.limit:
        rows = rows[:a.limit]
    print(f"已提交 {a.region} alpha：{len(rows)} 条")

    c = BrainClient()
    c.login()

    out = []
    for i, r in enumerate(rows):
        aid = r.get("alpha_id") or r.get("id")
        if not aid:
            continue
        for _ in range(5):
            d = c.get_alpha_details(aid)
            if d and d.get("checks") is not None:
                break
            time.sleep(2)
        if not d:
            print(f"  {aid}: 无详情")
            continue
        is_ = d.get("is") or {}
        checks = {x.get("name"): x for x in (is_.get("checks") or [])}
        lad = checks.get("IS_LADDER_SHARPE") or {}
        out.append({
            "aid": aid,
            "sh": is_.get("sharpe"),
            "fit": is_.get("fitness"),
            "ladder": lad.get("value"),
            "ladder_limit": lad.get("limit"),
            "ladder_res": lad.get("result"),
            "decay": (d.get("settings") or {}).get("decay"),
            "neut": (d.get("settings") or {}).get("neutralization"),
            "ops": (d.get("regular") or {}).get("operatorCount"),
        })
        if (i + 1) % 10 == 0:
            print(f"  ...{i + 1}/{len(rows)}")

    ok = [x for x in out if x["ladder"] is not None]
    print(f"\n拿到 ladder 读数 {len(ok)}/{len(out)} 条")
    if not ok:
        return 0

    ok.sort(key=lambda x: x["ladder"])
    print(f"{'alpha':10s} {'sh':>5s} {'fit':>5s} {'ladder':>7s} {'limit':>6s} {'res':10s} {'decay':>5s} {'ops':>4s}  neut")
    for x in ok:
        print(f"{x['aid']:10s} {x['sh'] or 0:5.2f} {x['fit'] or 0:5.2f} "
              f"{x['ladder']:7.2f} {x['ladder_limit'] or 0:6.2f} {str(x['ladder_res']):10s} "
              f"{x['decay'] or 0:5d} {x['ops'] or 0:4d}  {x['neut']}")

    n_ge = sum(1 for x in ok if x["ladder"] >= 1.58)
    n_fail = sum(1 for x in ok if x["ladder_res"] == "FAIL")
    print(f"\n汇总：ladder≥1.58 的 {n_ge}/{len(ok)} 条；平台判 FAIL 的 {n_fail} 条")
    print(f"      ladder 最低 {ok[0]['ladder']:.2f} / 中位 {ok[len(ok)//2]['ladder']:.2f} "
          f"/ 最高 {ok[-1]['ladder']:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
