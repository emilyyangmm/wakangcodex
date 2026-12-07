# -*- coding: utf-8 -*-
"""补扫：找出「杠杆选中了 base，但终审没用它」的族（只读，不改判）。

背景（2026-11-28）
    `_remember` 有两处 bug，让**降 PC 的杠杆白调**：
      ① 字段白名单里没有 `sibling`；
      ② mode 缺失时一律当「不是 FULL」（LEVER/LEG 行是 case 级设置，本身不带 mode）。
    后果链：sibling 把 PC 0.74→0.60 并选为 base，但它进不了 full_rows，
    final_request 只能从旧的一阶行挑（PC 还是高的那条）⇒ 终审 FAIL。

    🔴 数据在哪：`30_runs/smart_<计划>/families.jsonl` 存的是**完整 family**
    （`_close` 里 `append_jsonl(..., family)`），含 base / final_rows / pc_value。
    第一版本脚本读的 `state["closed"]` 只有 4 个字段，所以扫出 0 条 ——
    **是读错了来源，不是数据丢了**（Claude 审查指出）。

用法
    python tools/rescan_underrated.py
    python tools/rescan_underrated.py --emit 40_analysis/underrated_20261128.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "30_runs"

FINAL_VERDICTS = ("FINAL_FAIL", "NEAR", "EXHAUSTED", "PC_UNKNOWN")


def read_families(name):
    path = RUNS / f"smart_{name}" / "families.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def scan(name):
    rows = []
    for f in read_families(name):
        if f.get("status") == "ACTIVE":
            continue
        if str(f.get("verdict") or "") not in FINAL_VERDICTS:
            continue
        base = f.get("base") or {}
        b_alpha = base.get("alpha")
        finals = f.get("final_rows") or {}
        # base 为 null 或 final_rows 为空 ⇒ 这条记录本来就没走到终审，跳过
        # （不然会把「压根没跑杠杆」的族也算成「杠杆白调」）
        if not base or not b_alpha or not finals:
            continue
        # 核心判据：选为 base 的那条没进终审池 ⇒ 杠杆白调
        if b_alpha in finals:
            continue
        # base 是不是「杠杆产物」：sibling 字段，或 mechanism 里带 lever
        mech = str(base.get("mechanism") or "")
        is_lever = bool(base.get("sibling")) or ("lever" in mech) or ("leg_" in mech)
        # 终审实际用的最高 PC（用于对比：base 的 PC 是不是更低）
        fin_pc = None
        for a in finals:
            v = (f.get("final") or {}).get(a) or {}
            pc = v.get("pc") if isinstance(v, dict) else None
            if pc is not None and (fin_pc is None or pc > fin_pc):
                fin_pc = pc
        rows.append({
            "plan": name, "family": f.get("id"), "field": f.get("field"),
            "dataset": f.get("dataset"), "verdict": f.get("verdict"),
            "base_alpha": b_alpha, "base_pc": f.get("pc_value"),
            "base_sh": base.get("sharpe"), "base_fit": base.get("fitness"),
            "base_mechanism": mech, "base_sibling": base.get("sibling"),
            "base_is_lever": is_lever,
            "final_alphas": sorted(finals), "final_pc": fin_pc,
            "reason": str(f.get("reason") or "")[:120],
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plans", default="usa_d1_sweet,asi_pp")
    ap.add_argument("--emit", default=None)
    a = ap.parse_args()

    rows = []
    for name in [x.strip() for x in a.plans.split(",") if x.strip()]:
        rows += scan(name)

    total = sum(len(read_families(n)) for n in [x.strip() for x in a.plans.split(",") if x.strip()])
    print(f"读了 {total} 条 family 记录，其中 **{len(rows)} 个族的 base 没进终审池**\n")
    if not rows:
        print("没有可疑的族。")
        return 0

    # 杠杆产物 + base 的 PC 明显更低 ⇒ 最该重跑
    def worth(r):
        bp, fp = r["base_pc"], r["final_pc"]
        gain = (fp - bp) if (bp is not None and fp is not None) else 0
        return (not r["base_is_lever"], -(gain), bp if bp is not None else 9)
    rows.sort(key=worth)

    def f3(v):
        return "-" if v is None else f"{v:.3f}"

    print(f"{'family':9s} {'verdict':11s} {'base_pc':>8} {'final_pc':>9} {'杠杆':>5}  {'field':30s}")
    for r in rows[:40]:
        print(f"{r['family']:9s} {str(r['verdict']):11s} {f3(r['base_pc']):>8} "
              f"{f3(r['final_pc']):>9} {('Y' if r['base_is_lever'] else ''):>5}  "
              f"{str(r['field'])[:30]}")

    lever = [r for r in rows if r["base_is_lever"]]
    lower = [r for r in lever if r["base_pc"] is not None and r["final_pc"] is not None
             and r["base_pc"] < r["final_pc"] - 0.02]
    print(f"\n其中杠杆产物 {len(lever)} 个，**base 的 PC 明显低于终审那条的 {len(lower)} 个** —— 这批最值得重跑终审。")
    if lower:
        print("\n最该重跑的前 10 个：")
        for r in lower[:10]:
            print(f"  {r['plan']}/{r['family']}  {str(r['field'])[:36]}")
            print(f"      base {r['base_alpha']} PC {f3(r['base_pc'])} → 终审用的是 {r['final_alphas']} PC {f3(r['final_pc'])}")

    if a.emit:
        Path(a.emit).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写出 {a.emit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
