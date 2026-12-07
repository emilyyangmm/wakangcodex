# -*- coding: utf-8 -*-
"""补收/刷新一个批次的结果与检查项（不提交任何模拟）。

为什么需要它
    模拟 POST 返回后，`is.checks` 会**延迟几分钟**才出现。run.py 只等 sharpe 是不够的：
    checks 为空时 fails 也是空，很容易被误判成 PASS（实测踩过一次）。
    本工具等到 checks 真正出现为止，并把结果覆盖写回 results.json。

用法
    python tools/collect.py us30_a
    python tools/collect.py us30_a --wait 600 --show-checks 9ql1gwbo
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "foundation"))

import channels  # noqa: E402
from run import collect  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--wait", type=int, default=600, help="每条等 checks 的最长秒数")
    ap.add_argument("--show-checks", help="打印这条 alpha 的全部检查项")
    a = ap.parse_args(argv)

    outdir = ROOT / "30_runs" / a.tag
    ids = json.loads((outdir / "ids.json").read_text(encoding="utf-8"))
    from brain_client import BrainClient
    c = BrainClient(); c.login()

    rows = []
    for item in ids:
        aid = item.get("alpha_id")
        if not aid:
            continue
        t0, rec = time.time(), None
        while time.time() - t0 < a.wait:
            try:
                rec = collect(c, aid)
            except Exception as e:
                print(f"  {item['tag']}: 读取失败 {type(e).__name__}: {e}")
                time.sleep(10)
                continue
            if rec["sharpe"] is not None and rec["checks"]:
                break
            time.sleep(15)
        if not rec:
            continue
        rec["tag"] = item["tag"]
        rows.append(rec)
        state = "checks✓" if rec["checks"] else "checks空"
        print(f"  {rec['tag']:<5}{aid:<10} sh={rec['sharpe']} tvr={rec['tvr']} {state}")
        (outdir / "results.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n=== {a.tag}：{len(rows)}/{len(ids)} 条 ===")
    print(f"{'tag':<5}{'alpha':<10}{'sh':>6}{'fit':>6}{'tvr':>7}{'mg':>7}  {'REGULAR':<10}{'PP':<10}fails")
    for r in sorted(rows, key=lambda x: -(x["sharpe"] or -9)):
        m = {"sharpe": r["sharpe"], "tvr": r["tvr"], "n_ops": r["n_ops"],
             "n_fields": r["n_fields"], "ppc": None, "theme_matched": None}
        reg = channels.assess_channel(r["checks"], "REGULAR", "USA", m)
        pp = channels.assess_channel(r["checks"], "PP", "USA", m)
        print(f"{r['tag']:<5}{r['alpha_id']:<10}{r['sharpe'] or 0:>6.2f}{r['fitness'] or 0:>6.2f}"
              f"{(r['tvr'] or 0):>7.4f}{r['margin_bp']:>7.1f}  "
              f"{reg['verdict']:<10}{pp['verdict']:<10}{','.join(r['fails']) or '—'}")

    if a.show_checks:
        target = next((r for r in rows if r["alpha_id"] == a.show_checks), None)
        if target:
            print(f"\n=== {a.show_checks} 检查项全表 ===")
            for chk in target["checks"]:
                print(f"  {chk.get('name'):<34}{chk.get('result'):<10}"
                      f"{str(chk.get('value')):>10}  limit {chk.get('limit')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
