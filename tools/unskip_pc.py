# -*- coding: utf-8 -*-
"""清掉 state.json 里「因 PC 撞车而封库」的 skip_datasets 记录。

背景（2026-11-28 用户纠正）
    PC 是「这条 alpha 的 PnL vs 全平台所有用户已提交 alpha」的**表达式级**指标，
    不是库级。用库内 PC 中位数封库会误杀整库 —— imbalance5 我们只交过 1 条，
    不能因此判整库撞死。代码层已废（lib/pool_rules.py 的 pc_blacklist 恒返回空集），
    但 state.json 里已经写进去的 skip_datasets 是运行时数据，必须单独清。

    只清「PC 撞车」那批，保留「整库零产出」的库黑（那是效率判断，不是撞车判断）。

前提
    worker 必须已停止。运行中的 worker 会用内存里的 ai 覆盖 state.json，
    改了等于没改。若提示 worker 还在跑，先关掉回测窗口。

用法
    .\\py.cmd tools\\unskip_pc.py --dry-run
    .\\py.cmd tools\\unskip_pc.py
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 当初按「库级 PC 中位数 > 0.7」封掉的库，现在全部解封
PC_SKIPPED = [
    "intraday_pv_feats", "mmp_nlp_sentiment", "pattern_scores", "pv98",
    "risk62", "risk59", "shortinterest3", "dl_riskfree_returns", "risk65",
    "acquisition_model", "option8", "other455", "fundamental23",
    "techindi_model", "analyst69",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="usa_d1_sweet")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="跳过「worker 可能还在跑」的保护")
    a = ap.parse_args()

    p = ROOT / "30_runs" / f"smart_{a.name}" / "state.json"
    if not p.exists():
        print(f"找不到 {p}")
        return 2
    st = json.loads(p.read_text(encoding="utf-8"))
    lp = st.get("last_progress")
    if lp and time.time() - lp < 120 and not a.force:
        print(f"⚠️ worker 可能还在跑（last_progress {int(time.time()-lp)} 秒前）。"
              f"请先关掉回测窗口，或确认已停后加 --force。")
        return 3

    ai = st.setdefault("ai", {})
    sk = ai.get("skip_datasets") or {}
    removed, kept = [], []
    for ds in PC_SKIPPED:
        if ds in sk:
            removed.append((ds, str(sk[ds])[:50]))
    for ds, why in sk.items():
        if ds not in PC_SKIPPED:
            kept.append((ds, str(why)[:50]))

    print(f"当前 skip_datasets 共 {len(sk)} 个")
    print(f"  将解封（PC 撞车，判据错误）：{len(removed)} 个")
    for ds, why in removed:
        print(f"    - {ds:26s} {why}")
    print(f"  保留（整库零产出）：{len(kept)} 个")
    for ds, why in kept:
        print(f"    = {ds:26s} {why}")

    if a.dry_run:
        print("\n(dry-run，未写文件)")
        return 0
    if not removed:
        print("\n没有要解封的库")
        return 0

    bak = p.with_suffix(f".json.bak_{time.strftime('%Y%m%d_%H%M%S')}")
    shutil.copy2(p, bak)
    for ds, _ in removed:
        sk.pop(ds, None)
    ai["skip_datasets"] = sk
    p.write_text(json.dumps(st, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")
    print(f"\n已备份 {bak.name}")
    print(f"已解封 {len(removed)} 个库，剩余 skip {len(sk)} 个 → {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
