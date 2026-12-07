# -*- coding: utf-8 -*-
"""用真实 PC 读数重建「赛道级 PC 撞车表」foundation/pc_blacklist.txt。

为什么要重建
    旧表依据只有 71 条 checks.jsonl 里的 kind=pc 读数（2026-11-26 统计），样本太薄。
    2026-11-28 起 tools/pc_snapshot.py 能直接拉每条已提交 alpha 的 PC max（平台提交后
    UI 不再显示，但接口仍返回），拿到的是一手全量读数。

判据（两档，对应总纲 P41）
    硬黑 PC_BLACK : 库内 PC 中位数 > 0.70 且样本 >= 2  ⇒ 整库停（交什么都必超硬门）
    软标记 PC_WARN: 库内 PC 中位数 > 0.50 且样本 >= 2  ⇒ 能跑，但交的时候按「不值钱」处理
    样本 = 1 只写提示，不封库（单样本不足以判死一个库）

输入
    30_runs/submitted_log.jsonl   已提交 alpha 的 datasets 归属
    30_runs/submitted_pc.json     已提交 alpha 的 PC 读数（pc_snapshot.py 产出）

输出
    foundation/pc_blacklist.txt   （覆盖，旧文件自动备份）
    foundation/pc_warn.txt        （软标记，仅供参考，回测器不读）

用法
    .\\py.cmd tools\\rebuild_pc_blacklist.py --dry-run
    .\\py.cmd tools\\rebuild_pc_blacklist.py
"""
from __future__ import annotations

import argparse
import json
import shutil
import statistics
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "30_runs"
FOUND = ROOT / "foundation"


def load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:  # noqa: BLE001
                pass
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cut", type=float, default=0.70, help="硬黑中位数阈值")
    ap.add_argument("--warn", type=float, default=0.50, help="软标记中位数阈值")
    ap.add_argument("--min-n", type=int, default=2, help="判死一个库至少要几条读数")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    subs = load_jsonl(RUNS / "submitted_log.jsonl")
    pcs = json.loads((RUNS / "submitted_pc.json").read_text(encoding="utf-8")) \
        if (RUNS / "submitted_pc.json").exists() else {}

    by_ds: dict[str, list[float]] = defaultdict(list)
    unknown = 0
    multi = 0
    for r in subs:
        aid = r.get("alpha")
        p = (pcs.get(aid) or {}).get("pc")
        if p is None:
            unknown += 1
            continue
        dss = r.get("datasets") or []
        # 多库 alpha 的 PC 是「整条 alpha 对生产池」的一个数，复制给每个库会让库级统计失真
        # （实测：一条 6 库 alpha 的 0.713 被记到 6 个库头上）。库级判断只用单库 alpha。
        if len(dss) != 1:
            multi += 1
            continue
        by_ds[dss[0]].append(float(p))

    rows = []
    for ds, vals in by_ds.items():
        n = len(vals)
        med = statistics.median(vals)
        hit = sum(1 for v in vals if v > a.cut) / n
        rows.append({"ds": ds, "n": n, "med": med, "max": max(vals), "hit": hit})
    rows.sort(key=lambda x: (-x["med"], -x["n"]))

    hard = [r for r in rows if r["n"] >= a.min_n and r["med"] > a.cut]
    warn = [r for r in rows if r["n"] >= a.min_n and a.warn < r["med"] <= a.cut]
    single = [r for r in rows if r["n"] < a.min_n]

    print(f"已提交 {len(subs)} 条，{len(subs)-unknown} 条有 PC（单库 {len(subs)-unknown-multi}、多库 {multi} 已剔除）；"
          f"覆盖 {len(by_ds)} 个库")
    print(f"\n硬黑（中位数>{a.cut} 且 n>={a.min_n}）：{len(hard)} 个库")
    for r in hard:
        print(f"  {r['ds'][:34]:36s} n={r['n']:2d} 中位={r['med']:.3f} 命中={r['hit']*100:3.0f}% 最高={r['max']:.3f}")
    print(f"\n软标记（中位数{a.warn}~{a.cut}）：{len(warn)} 个库")
    for r in warn:
        print(f"  {r['ds'][:34]:36s} n={r['n']:2d} 中位={r['med']:.3f} 最高={r['max']:.3f}")
    print(f"\n单样本（只提示不封）：{len(single)} 个库")
    for r in single[:10]:
        print(f"  {r['ds'][:34]:36s} n=1  PC={r['med']:.3f}")

    if a.dry_run:
        print("\n(dry-run，未写文件)")
        return 0

    stamp = time.strftime("%Y-%m-%d %H:%M")
    out = [f"# 赛道级 PC 撞车表：整个数据集的生产相关性已经撞死，整库停",
           f"# 依据：30_runs/submitted_pc.json 的实测 PC max（{len(subs) - unknown} 条已提交 alpha，{stamp} 生成）",
           f"# 判据：PC 中位数 > {a.cut} 且样本 >= {a.min_n} ⇒ 整库停；样本 1 条只做提示",
           f"# 旧表由 checks.jsonl 的 71 条读数生成，样本太薄，本表已替换",
           "#", "# 库名  样本数  PC中位数  命中率  最高PC  置信度"]
    for r in hard:
        conf = "高" if r["n"] >= 4 else "中"
        out.append(f"{r['ds']:<20s} {r['n']:2d}  {r['med']:.3f}  {r['hit']*100:3.0f}%  {r['max']:.3f}  {conf}")
    for r in single:
        if r["med"] > a.cut:
            out.append(f"# 单样本提示：{r['ds']} PC={r['med']:.3f}（不封库）")

    p = FOUND / "pc_blacklist.txt"
    if p.exists():
        bak = p.with_suffix(f".txt.bak_{time.strftime('%Y%m%d_%H%M%S')}")
        shutil.copy2(p, bak)
        print(f"\n旧表已备份 {bak.name}")
    p.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"已写入 {p}（{len(hard)} 个硬黑库）")

    w = FOUND / "pc_warn.txt"
    wl = [f"# 软标记：库内 PC 中位数 {a.warn}~{a.cut}，能跑但交的时候按「不值钱」处理（总纲 P41）",
          f"# {stamp} 生成"] + [f"{r['ds']}" for r in warn]
    w.write_text("\n".join(wl) + "\n", encoding="utf-8")
    print(f"已写入 {w}（{len(warn)} 个软标记库）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
