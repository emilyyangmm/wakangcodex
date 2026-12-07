# -*- coding: utf-8 -*-
"""对 _harvest.json 里 PC 为 None 的候选重新探相关性（加长轮询）。

直方图端点 `GET /alphas/{id}/correlations/prod` 有时要算十几秒才返回，
harvest 默认只等 6 轮，很多会拿到 None。这个脚本专门补读。

用法
    python tools/pc_reprobe.py
    python tools/pc_reprobe.py --max-pc 0.66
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


def probe(c: BrainClient, aid: str, tries: int = 25) -> float | None:
    for i in range(tries):
        r = c._request("GET", f"{API}/alphas/{aid}/correlations/prod")
        if r.text.strip():
            try:
                recs = r.json().get("records", [])
            except Exception:
                return None
            nz = [(lo, hi, n) for lo, hi, n in recs if n and n > 0]
            return max(nz, key=lambda x: x[1])[0] if nz else None
        ra = r.headers.get("Retry-After")
        time.sleep(min(float(ra), 10) if ra else 4)
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="30_runs/_harvest.json")
    ap.add_argument("--max-pc", type=float, default=0.70)
    ap.add_argument("--limit", type=int, default=8, help="最多补读几条（避免长时间轮询）")
    ap.add_argument("--tries", type=int, default=6, help="单条最多轮询次数")
    a = ap.parse_args(argv)

    p = Path(a.file)
    if not p.is_absolute():
        p = ROOT / p
    rows = json.loads(p.read_text(encoding="utf-8"))
    todo = sorted([r for r in rows if r.get("pc") is None],
                  key=lambda r: -(r["sharpe"] or 0))[: a.limit]
    print(f"待补读 {len(todo)} 条（按 Sharpe 降序，最多 {a.limit} 条）...")

    c = BrainClient(); c.login()
    for i, r in enumerate(todo, 1):
        r["pc"] = probe(c, r["aid"], tries=a.tries)
        print(f"  [{i}/{len(todo)}] {r['aid']:<10} sh {r['sharpe']:>5.2f} "
              f"tvr {r['turnover']:>6.3f} PC {r['pc']}")
        time.sleep(0.2)

    p.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    good = sorted([r for r in rows if r.get("pc") is not None and r["pc"] < a.max_pc],
                  key=lambda r: -(r["sharpe"] or 0))
    print(f"\n=== PC < {a.max_pc} 的候选（{len(good)} 条，按 Sharpe 降序）===")
    print(f"{'aid':<10}{'sh':>6}{'fit':>6}{'tvr':>7}{'ops':>4}{'PC':>6}  表达式")
    for r in good:
        print(f"{r['aid']:<10}{r['sharpe']:>6.2f}{r['fitness']:>6.2f}{r['turnover']:>7.3f}"
              f"{str(r.get('op_count')):>4}{r['pc']:>6.2f}  {r['code'][:58]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
