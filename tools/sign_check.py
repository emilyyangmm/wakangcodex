# -*- coding: utf-8 -*-
"""跨区符号一致性分析：哪些字段适合跟 USA 一起做 RA。

原理
    RA 要求同一表达式在各地区「同向」且都过线。
    所以先在自己的便宜区（EUR/ASI）测，再决定要不要占用 USA 配额。

用法
    python tools/sign_check.py sig1_eur sig1_asi
    python tools/sign_check.py sig1_eur sig1_asi --out 30_runs/sign_sig1.json

输出
    每个「字段 + 形状」在各区的 Sharpe/Fitness，并标注：
      CONSISTENT+   所有区都为正值且 >= 阈值
      CONSISTENT-   所有区都为负值（反向即正，可考虑反转）
      MIXED         符号不一致 ⇒ RA 不可用
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def spec_map(tag: str) -> dict[str, str]:
    """从 20_batches/<tag>.json 建 表达式→note 映射。"""
    p = ROOT / "20_batches" / f"{tag}.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    return {norm(c["expr"]): c["note"] for c in d["cases"]}


def results(tag: str) -> dict[str, dict]:
    """读 30_runs/<tag>/results.json（由 run_pool collect 生成）。"""
    p = ROOT / "30_runs" / tag / "results.json"
    if not p.exists():
        return {}
    rows = json.loads(p.read_text(encoding="utf-8"))
    out = {}
    for r in rows:
        out[r.get("alpha")] = r
    return out


def alpha_codes(c: BrainClient, ids: list[str]) -> dict[str, str]:
    out = {}
    for aid in ids:
        r = c.get(f"{API}/alphas/{aid}")
        if r.status_code == 200:
            try:
                out[aid] = norm((r.json().get("regular") or {}).get("code", ""))
            except Exception:  # noqa: BLE001
                pass
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tags", nargs="+")
    ap.add_argument("--out", default="30_runs/sign_check.json")
    ap.add_argument("--min-sharpe", type=float, default=1.0)
    a = ap.parse_args()

    c = BrainClient(); c.login()
    table: dict[str, dict[str, dict]] = {}   # note -> tag -> {sharpe,fitness}

    for tag in a.tags:
        smap = spec_map(tag)
        res = results(tag)
        codes = alpha_codes(c, list(res))
        for aid, code in codes.items():
            note = smap.get(code)
            if not note:
                continue
            r = res[aid]
            table.setdefault(note, {})[tag] = {
                "alpha": aid, "sharpe": r.get("sharpe"), "fitness": r.get("fitness"),
            }

    rows = []
    for note, per in table.items():
        vals = [v.get("sharpe") for v in per.values() if v.get("sharpe") is not None]
        if not vals:
            continue
        all_pos = all(v > 0 for v in vals)
        all_neg = all(v < 0 for v in vals)
        strong = all(abs(v) >= a.min_sharpe for v in vals)
        if all_pos and strong:
            verdict = "CONSISTENT+"
        elif all_neg and strong:
            verdict = "CONSISTENT-"
        elif all_pos or all_neg:
            verdict = "同向但弱"
        else:
            verdict = "MIXED"
        rows.append({"note": note, "verdict": verdict, "per_region": per,
                     "min_abs_sharpe": min(abs(v) for v in vals)})

    rows.sort(key=lambda r: (r["verdict"] != "CONSISTENT+", -r["min_abs_sharpe"]))
    ok = [r for r in rows if r["verdict"] == "CONSISTENT+"]
    print(f"{'判定':<14}{'min|sh|':>8}  字段 / 形状")
    for r in rows[:30]:
        print(f"{r['verdict']:<14}{r['min_abs_sharpe']:>8.2f}  {r['note']}")
    print(f"\n✅ 可交给 USA 配对的字段（各区同为正且 >= {a.min_sharpe}）: {len(ok)} 条")
    for r in ok:
        print("   ", r["note"])

    p = ROOT / a.out
    p.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"→ {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
