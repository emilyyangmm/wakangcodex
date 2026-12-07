# -*- coding: utf-8 -*-
"""已遍历台账（v3）：用 **job id → case** 正确关联，输出维度化索引。

修复历史缺陷
    v1/v2 从结果里的 note 文本猜数据集与字段，note 缺失或被截断就统计错。
    现在改为：jobs.jsonl 的 case 给出 dataset/fields/settings，results.jsonl 按 job id 关联结果，
    只有「有 Alpha + 指标完整」的记录才算有效回测。

产出
    foundation/traversed_index.tsv   维度化索引（检索用；**不能用来判断是否测完**）
    foundation/traversed_fields.txt  仅检索的字段清单（生成器禁止据此跳过）
    50_delivery/traversed_map.md     人读汇总
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "30_runs"

# run_pool 批次的 note 形如 "analyst10 · anl10_det_... · ts_delta5 · VECTOR · a=0"
_NOTE = re.compile(r"^(?P<ds>[^\s·]+)\s*·\s*(?P<field>[^\s·]+)\s*·")


def _load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    out = []
    for ln in p.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        try:
            out.append(json.loads(ln))
        except Exception:  # noqa: BLE001
            continue
    return out


def _absorb_pool_results(d: Path, agg: dict) -> int:
    """吸收 run_pool 批次（`30_runs/<tag>/`，没有 jobs.jsonl/spec.json）。

    为什么需要这一支
        原实现只扫 `wave_*` 目录，而 `run_pool.py pump` 的产物目录不带 wave_ 前缀，
        于是这类批次**从来没进过台账**——2026-11-20 出现过「字段明明跑过、
        索引里却查不到、池子进度把它算成待跑」的情况。
        这类批次没有 job 键，因此不参与作业判重，只补覆盖率台账。

    字段名从哪来（重要）
        不能从 results.jsonl 的 note 反解：生成器把 note 写成 `field[:30]`，
        **超过 30 字符的字段名会被截断**，写进索引就是错的键
        （2026-11-20 的 `netprofit_y1_estimate_skewness_alt` 被存成
        `netprofit_y1_estimate_skewness`，导致 --exclude-tested 认不出、重跑一遍）。
        改为优先读 `20_batches/<tag>.json` 的 cases（tag → dataset/field 精确映射），
        只有批次文件缺失时才退回 note。
    """
    recs = _load_jsonl(d / "results.jsonl")
    if not recs:
        return 0

    spec = {}
    spec_p = ROOT / "20_batches" / f"{d.name}.json"
    if spec_p.exists():
        try:
            spec = json.loads(spec_p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            spec = {}
    by_tag = {}
    for c in spec.get("cases") or []:
        flds = c.get("fields") or []
        if c.get("tag") and flds and c.get("dataset"):
            by_tag[c["tag"]] = (c["dataset"], flds[0])

    n = 0
    for r in recs:
        if r.get("sharpe") is None:
            continue
        hit = by_tag.get(r.get("case_tag") or "")
        if hit:
            ds, fld = hit
        else:
            m = _NOTE.match(r.get("note") or "")
            if not m:
                continue
            ds, fld = m.group("ds"), m.group("field")
        key = (r.get("region"), r.get("universe"), r.get("delay"), ds, fld)
        a = agg[key]
        a["exprs"] += 1
        a["batches"].add(d.name)
        a["valid"] += 1
        if a["best"] is None or r["sharpe"] > a["best"]:
            a["best"] = r["sharpe"]
        n += 1
    return n


_SMART_LISTS = ("full_rows", "finals", "final_rows", "shape_rows", "pc_rows")
_REASON_SHARPE = re.compile(r"Sharpe\s*\|?\s*([0-9]+(?:\.[0-9]+)?)")


def _absorb_smart_results(d: Path, agg: dict, region=None, universe=None, delay=None) -> int:
    """吸收 smart_machine 族台账（`30_runs/smart_*/families.jsonl`）。

    为什么需要这一支
        smart_machine 的产物是 families.jsonl + plan.json，**没有** jobs.jsonl、
        也没有 results.jsonl，所以原来两个分支都接不住，这类批次从来没进过台账。
        2026-11-26 发现撞车地图停在 11-20，根因就是 11-21 之后的主力产出
        （usa_d1_ra 3763 族、asi_pp）一条都没并进来。

    sharpe 从哪来
        families.jsonl 顶层没有 sharpe，只有 verdict / reason 文本。
        数值藏在各阶段子行里：full_rows / finals / final_rows / shape_rows / pc_rows。
        全部子行收进来取 max。宁高不宁低——宁可把字段判活，也不要漏读一行把有货的判死。

    verdict 语义（见 tools/smart_policy.py:627/672）
        NO_SEED         一阶 5 形态最好 |Sharpe| 不够，没开种子 → 结论可信
        QUICK_ARTIFACT  FULL 确认后最好 Sharpe 仍不够 → 结论可信
        两者都算「已跑穿」，可以进判死名单。
    """
    recs = _load_jsonl(d / "families.jsonl")
    if not recs:
        return 0
    n = 0
    for fam in recs:
        ds, fld = fam.get("dataset"), fam.get("field")
        if not ds or not fld:
            continue
        best = None
        for k in _SMART_LISTS:
            for row in fam.get(k) or []:
                if not isinstance(row, dict):
                    continue
                s = row.get("sharpe")
                if isinstance(s, (int, float)) and (best is None or s > best):
                    best = float(s)
        if best is None:
            # NO_SEED 族没有 full_rows，数值只在 reason 里：
            #   "一阶最好 |Sharpe| 0.34" / "FULL 确认最好 Sharpe 1.44"
            m = _REASON_SHARPE.search(fam.get("reason") or "")
            if m:
                try:
                    best = float(m.group(1))
                except ValueError:
                    best = None
        key = (region, universe, delay, ds, fld)
        a = agg[key]
        a["exprs"] += max(len(fam.get("jobs") or []), 1)
        a["batches"].add(d.name)
        a["valid"] += 1
        if best is not None and (a["best"] is None or best > a["best"]):
            a["best"] = best
        n += 1
    return n


def main() -> int:
    # (region, universe, delay, dataset, field) -> 统计
    agg: dict[tuple, dict] = defaultdict(lambda: {"exprs": 0, "valid": 0,
                                                  "best": None, "batches": set()})
    seen_jobs = 0
    skipped = 0

    for d in sorted(p for p in RUNS.iterdir() if p.is_dir()) if RUNS.exists() else []:
        jobs = _load_jsonl(d / "jobs.jsonl")
        if not jobs:
            # 不是 wave_ 结构：① smart 族台账（families.jsonl + plan.json）
            #                ② run_pool 结果（results.jsonl，按 note / 批次反解）
            if (d / "families.jsonl").exists():
                st = {}
                plan_p = d / "plan.json"
                if plan_p.exists():
                    try:
                        st = (json.loads(plan_p.read_text(encoding="utf-8")) or {}).get("settings") or {}
                    except Exception:  # noqa: BLE001
                        st = {}
                seen_jobs += _absorb_smart_results(d, agg, st.get("region"),
                                                  st.get("universe"), st.get("delay"))
            else:
                seen_jobs += _absorb_pool_results(d, agg)
            continue
        spec_p = d / "spec.json"
        spec = {}
        if spec_p.exists():
            try:
                spec = json.loads(spec_p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                spec = {}
        base = spec.get("settings") or {}
        region = spec.get("region") or base.get("region")
        universe = spec.get("universe") or base.get("universe")
        delay = base.get("delay")

        # 结果按 job 归并（后者覆盖前者）
        latest: dict[str, dict] = {}
        for r in _load_jsonl(d / "results.jsonl"):
            if r.get("job"):
                latest[r["job"]] = r

        for j in jobs:
            case = j.get("case") or {}
            fields = case.get("fields") or []
            ds = case.get("dataset")
            if not fields or not ds:
                skipped += 1
                continue
            seen_jobs += 1
            key = (region, universe, delay, ds, fields[0])
            a = agg[key]
            a["exprs"] += 1
            a["batches"].add(d.name)
            rec = latest.get(j["job"]) or {}
            if (rec.get("status") in ("OK", "REUSED") and rec.get("alpha")
                    and rec.get("sharpe") is not None and rec.get("fitness") is not None):
                a["valid"] += 1
                if a["best"] is None or rec["sharpe"] > a["best"]:
                    a["best"] = rec["sharpe"]

    print(f"作业 {seen_jobs} 条（无法关联跳过 {skipped}）→ {len(agg)} 个 维度组合")

    idx = ROOT / "foundation" / "traversed_index.tsv"
    with idx.open("w", encoding="utf-8", newline="") as f:
        f.write("dim_key\tregion\tuniverse\tdelay\tdataset\tfield\texprs\tvalid\tbest_sharpe\tbatches\n")
        for (rg, un, dl, ds, fld), a in sorted(agg.items(), key=lambda kv: kv[0][3:5]):
            dim = "|".join("" if x is None else str(x) for x in (rg, un, dl, ds, fld))
            best = "" if a["best"] is None else f"{a['best']:.4f}"
            f.write(f"{dim}\t{rg or ''}\t{un or ''}\t{dl if dl is not None else ''}\t{ds}\t{fld}"
                    f"\t{a['exprs']}\t{a['valid']}\t{best}\t{','.join(sorted(a['batches'])[:3])}\n")
    print(f"→ {idx}")

    fields = sorted({k[4] for k in agg})
    (ROOT / "foundation" / "traversed_fields.txt").write_text(
        "# ⚠️ 仅用于检索历史证据，**禁止用于跳过作业**。\n"
        "# 跳过必须匹配 tools/jobkey.py 的 v1 作业键，且该键有本阶段完整指标。\n"
        "# 维度化索引见 foundation/traversed_index.tsv\n" + "\n".join(fields),
        encoding="utf-8")
    print(f"→ traversed_fields.txt（{len(fields)} 字段，仅检索用）")

    rows = sorted(agg.items(), key=lambda kv: -(kv[1]["best"] or -9))
    lines = ["# 已遍历台账（job id → case 关联）", "",
             f"> {seen_jobs} 条作业 / {len(agg)} 个维度组合 / {len(fields)} 个字段。",
             "> **索引只用于检索**；是否测完由 `tools/coverage.py` 按清单判定。", "",
             "| 数据集 | 字段 | 池 | 表达式 | 有效 | 最好 Sharpe | 批次 |",
             "|---|---|---|---:|---:|---:|---|"]
    for (rg, un, dl, ds, fld), a in rows[:500]:
        best = "" if a["best"] is None else f"{a['best']:.2f}"
        lines.append(f"| {ds} | `{fld}` | {un or ''} | {a['exprs']} | {a['valid']} | {best} | "
                     f"{','.join(sorted(a['batches'])[:2])} |")
    out = ROOT / "50_delivery" / "traversed_map.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
