# -*- coding: utf-8 -*-
"""列出 USA 区已提交 alpha 的样本外（OS）表现，用于 AQP 比赛选 3 条。

比赛口径（AQP202611）：
    给 3 条已提交的 USA alpha 打标签 + 写说明；
    评分 = 样本外 Sharpe（OS Sharpe）+ 说明里假设的质量；并列时看平均 OS Fitness。

用法
    python tools/aqp_pick.py
    python tools/aqp_pick.py --region USA --top 15
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def stat(d, *keys):
    for k in keys:
        v = d.get(k)
        if v is not None:
            return v
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="USA")
    ap.add_argument("--top", type=int, default=15)
    a = ap.parse_args(argv)

    c = BrainClient(); c.login()
    rows, off = [], 0
    while True:
        r = c.get(f"{API}/users/self/alphas",
                  params={"limit": 50, "offset": off, "status": "ACTIVE"})
        if r.status_code != 200:
            break
        page = r.json().get("results", [])
        if not page:
            break
        rows += page
        off += 50
        if len(page) < 50:
            break
    print(f"ACTIVE 共 {len(rows)} 条")

    picks = []
    for x in rows:
        st = x.get("settings") or {}
        if (st.get("region") or "") != a.region:
            continue
        is_ = x.get("is") or {}
        os_ = x.get("os") or {}
        picks.append({
            "aid": x.get("id"),
            "is_sh": stat(is_, "sharpe"), "is_fit": stat(is_, "fitness"),
            "is_tvr": stat(is_, "turnover"),
            "os_sh": stat(os_, "sharpe"), "os_fit": stat(os_, "fitness"),
            "os_ret": stat(os_, "returns"),
            "start": stat(os_, "startDate"),
            "delay": st.get("delay"),
            "tags": x.get("tags") or [],
            "type": x.get("type"),
            "code": ((x.get("regular") or {}).get("code") or "")[:60],
        })

    # 有 OS 读数的排前面，按 OS Sharpe 降序
    picks.sort(key=lambda p: (p["os_sh"] is None, -(p["os_sh"] or 0), -(p["is_sh"] or 0)))
    print(f"\n{a.region} 区 {len(picks)} 条\n")
    print(f"{'alpha':<10}{'IS_sh':>7}{'IS_fit':>7}{'OS_sh':>7}{'OS_fit':>7}{'delay':>6}{'type':<9}  tags")
    for p in picks[: a.top]:
        f = lambda v: f"{v:.2f}" if isinstance(v, (int, float)) else "  - "  # noqa: E731
        print(f"{p['aid']:<10}{f(p['is_sh']):>7}{f(p['is_fit']):>7}{f(p['os_sh']):>7}"
              f"{f(p['os_fit']):>7}{str(p['delay']):>6}{str(p['type']):<9}  {','.join(p['tags'])}")

    have_os = [p for p in picks if p["os_sh"] is not None]
    print(f"\n有 OS 读数的 {len(have_os)} 条；OS Sharpe > 0 的 {sum(1 for p in have_os if p['os_sh'] > 0)} 条")
    if have_os:
        print("\n按 OS Sharpe 的前 3 条：")
        for p in have_os[:3]:
            print(f"  {p['aid']}  OS_sh {p['os_sh']:.2f}  OS_fit {p['os_fit']}  "
                  f"IS_sh {p['is_sh']:.2f}  换手 {p['is_tvr']:.3f}  {p['code']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
