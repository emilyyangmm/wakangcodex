# -*- coding: utf-8 -*-
"""从「已模拟但没提交」的存量里回收候选 —— 零模拟成本。

为什么可行
    1. `GET /alphas/{id}/correlations/prod` 返回**与全平台生产池的相关性直方图**，
       最高非空区间就是 PC。实测：
           GrmA3j6J → [0.7,0.8)  而 /check 的 PC = 0.7148
           qM7rgN5j → [0.8,0.9)  而 /check 的 PC = 0.8173
       ⇒ **PC 可以在提交前读出来**，这是「PC 优先筛选」的前提。
    2. 账户里有上万条 UNSUBMITTED alpha，其中一定有已经满足全套门槛的。

流程
    列 UNSUBMITTED → 逐条读详情 → 按硬指标粗筛 → 对幸存者探 PC → 排序输出

用法
    python tools/harvest.py --limit 120
    python tools/harvest.py --limit 300 --max-pc 0.65 --min-sharpe 1.58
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


def prod_corr_max(c: BrainClient, aid: str, tries: int = 6) -> float | None:
    """读生产池相关性直方图，返回最高非空区间的下界（≈PC）。"""
    for _ in range(tries):
        r = c._request("GET", f"{API}/alphas/{aid}/correlations/prod")
        if r.text.strip():
            try:
                recs = r.json().get("records", [])
            except Exception:
                return None
            nz = [(lo, hi, n) for lo, hi, n in recs if n and n > 0]
            return max(nz, key=lambda x: x[1])[0] if nz else None
        ra = r.headers.get("Retry-After")
        time.sleep(min(float(ra), 8) if ra else 3)
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=120, help="扫描多少条 UNSUBMITTED")
    ap.add_argument("--min-sharpe", type=float, default=1.58)
    ap.add_argument("--min-fitness", type=float, default=1.0)
    ap.add_argument("--tvr", default="0.16,0.30")
    ap.add_argument("--max-pc", type=float, default=0.70)
    ap.add_argument("--region", default="USA")
    ap.add_argument("--sleep", type=float, default=0.25)
    a = ap.parse_args(argv)

    lo, hi = [float(x) for x in a.tvr.split(",")]
    c = BrainClient(); c.login()

    ids, off = [], 0
    while len(ids) < a.limit:
        r = c.get(f"{API}/users/self/alphas",
                  params={"limit": 50, "offset": off, "status": "UNSUBMITTED"})
        if r.status_code != 200:
            print(f"列表 {r.status_code}: {r.text[:120]}"); break
        page = r.json().get("results", [])
        if not page:
            break
        ids += [x["id"] for x in page]
        off += 50
        if len(page) < 50:
            break
    ids = ids[: a.limit]
    print(f"扫描 {len(ids)} 条 UNSUBMITTED ...")

    passed, stats = [], {"total": 0, "hard_ok": 0, "no_fail": 0, "tvr_ok": 0}
    for i, aid in enumerate(ids, 1):
        try:
            d = c.get_alpha_details(aid)
        except Exception:
            continue
        stats["total"] += 1
        is_ = d.get("is") or {}
        st = d.get("settings") or {}
        if (st.get("region") or "") != a.region or st.get("delay") != 1:
            continue
        sh, fit, tvr = is_.get("sharpe"), is_.get("fitness"), is_.get("turnover")
        if not sh or not fit or not tvr:
            continue
        if sh < a.min_sharpe or fit < a.min_fitness:
            continue
        stats["hard_ok"] += 1
        if not (lo <= tvr <= hi):
            continue
        stats["tvr_ok"] += 1
        checks = is_.get("checks") or []
        fails = [x.get("name") for x in checks if x.get("result") == "FAIL"]
        if fails:
            continue
        stats["no_fail"] += 1
        passed.append({"aid": aid, "sharpe": sh, "fitness": fit, "turnover": tvr,
                       "margin_bp": round((is_.get("margin") or 0) * 10000, 2),
                       "decay": st.get("decay"), "universe": st.get("universe"),
                       "neutralization": st.get("neutralization"),
                       "code": (d.get("regular") or {}).get("code") or "",
                       "op_count": (d.get("regular") or {}).get("operatorCount")})
        if i % 20 == 0:
            print(f"  {i}/{len(ids)} ... 已通过 {len(passed)}")
        time.sleep(a.sleep)

    print(f"\n粗筛：总 {stats['total']} → 硬指标 {stats['hard_ok']} + 换手 {stats['tvr_ok']} → 无 FAIL {stats['no_fail']}")

    for r in passed:
        r["pc"] = prod_corr_max(c, r["aid"])
        time.sleep(0.3)

    passed.sort(key=lambda r: (r["pc"] if r["pc"] is not None else 9, -(r["sharpe"] or 0)))
    print(f"\n{'aid':<10}{'sh':>6}{'fit':>6}{'tvr':>7}{'ops':>4}{'PC':>7}  表达式")
    for r in passed:
        mark = "✅" if (r["pc"] is not None and r["pc"] < a.max_pc) else "  "
        print(f"{r['aid']:<10}{r['sharpe']:>6.2f}{r['fitness']:>6.2f}{r['turnover']:>7.3f}"
              f"{str(r['op_count']):>4}{str(r['pc']):>7}  {mark}{r['code'][:62]}")

    good = [r for r in passed if r["pc"] is not None and r["pc"] < a.max_pc]
    out = ROOT / "30_runs" / "_harvest.json"
    out.write_text(json.dumps(passed, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nPC < {a.max_pc} 的候选：{len(good)} 条（明细已写 {out}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
