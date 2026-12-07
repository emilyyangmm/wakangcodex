# -*- coding: utf-8 -*-
"""六维自查：算每条的算子/字段数，以及全账户的算子/字段覆盖。

对照平台 `Tie breaker criteria`（2026-Q4）：
    Operators per Alpha 4.3（越低越好）  Operators used 22（越高越好）
    Fields per Alpha 3.15（越低越好）    Fields used 121（越高越好）

用法
    python tools/six_dim.py                          # 扫全部 20_batches/*.json
    python tools/six_dim.py 20_batches/us30_l.json   # 只看一批
    python tools/six_dim.py --submitted              # 只用 submissions.jsonl 里已交的
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from run import parse_expr  # noqa: E402

# 你账户 `Tie breaker criteria` 面板 2026-Q4 的**当前读数**（不是门槛、不是基准）
BENCH = {"ops_per_alpha": 4.3, "ops_used": 22, "fields_per_alpha": 3.15, "fields_used": 121}


def scan(spec_paths: list[Path]) -> tuple[list[dict], set[str], set[str]]:
    rows, ops_all, flds_all = [], set(), set()
    for p in spec_paths:
        spec = json.loads(p.read_text(encoding="utf-8"))
        for case in spec.get("cases", []):
            pr = parse_expr(case["expr"])
            rows.append({
                "batch": p.stem, "tag": case.get("tag"),
                "n_ops": len(pr["operators"]), "n_fields": len(pr["fields"]),
                "ops": pr["operators"], "fields": pr["fields"],
            })
            ops_all |= set(pr["operators"])
            flds_all |= set(pr["fields"])
    return rows, ops_all, flds_all


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("specs", nargs="*")
    ap.add_argument("--submitted", action="store_true")
    a = ap.parse_args(argv)

    if a.specs:
        paths = [Path(x) if Path(x).is_absolute() else ROOT / x for x in a.specs]
    else:
        paths = sorted((ROOT / "20_batches").glob("*.json"))
        paths = [p for p in paths if not p.name.startswith("_")]
    if not paths:
        print("没有找到批次 spec")
        return 1

    rows, ops_all, flds_all = scan(paths)
    if not rows:
        print("spec 里没有 cases")
        return 1

    print(f"{'batch':<10}{'tag':<5}{'ops':>4}{'fields':>7}  operators")
    for r in rows:
        print(f"{r['batch']:<10}{r['tag']:<5}{r['n_ops']:>4}{r['n_fields']:>7}  {','.join(r['ops'])}")

    n = len(rows)
    avg_ops = sum(r["n_ops"] for r in rows) / n
    avg_flds = sum(r["n_fields"] for r in rows) / n
    print("\n=== 汇总 ===")
    print(f"  条数                {n}")
    print(f"  平均算子/条         {avg_ops:.2f}   （你当前 {BENCH['ops_per_alpha']}，越低越好）"
          f"  {'✅' if avg_ops <= BENCH['ops_per_alpha'] else '⚠️ 偏高'}")
    print(f"  平均字段/条         {avg_flds:.2f}   （你当前 {BENCH['fields_per_alpha']}，越低越好）"
          f"  {'✅' if avg_flds <= BENCH['fields_per_alpha'] else '⚠️ 偏高'}")
    print(f"  不同算子数          {len(ops_all)}   （你当前 {BENCH['ops_used']}，越高越好）"
          f"  {len(ops_all)}/{BENCH['ops_used']} = {len(ops_all)/BENCH['ops_used']*100:.0f}%")
    print(f"  不同字段数          {len(flds_all)}   （你当前 {BENCH['fields_used']}，越高越好）"
          f"  {len(flds_all)}/{BENCH['fields_used']} = {len(flds_all)/BENCH['fields_used']*100:.0f}%")
    print(f"\n  算子覆盖：{','.join(sorted(ops_all))}")
    missing_hint = [
        "ts_zscore", "ts_rank", "winsorize", "ts_decay_linear", "ts_mean",
        "vector_neut", "group_zscore", "ts_std_dev", "ts_corr", "ts_regression",
        "bucket", "trade_when", "densify", "ts_av_diff", "ts_arg_max",
    ]
    unused = [o for o in missing_hint if o not in ops_all]
    if unused:
        print(f"  建议补的算子（这些你还没用过）：{', '.join(unused[:10])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
