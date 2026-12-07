# -*- coding: utf-8 -*-
"""覆盖报告 —— 把「有结果 / 跑完 / 可以下结论」拆成三个独立判断。

协议（WORKFLOW.md §3、§5、§94）
    - 覆盖统计以**清单（spec）**为分母，以**可核验作业键 + 本阶段完整指标**为分子。
    - 「字段范围内一次命中只计为已触达」，不代表该字段测完。
    - 只有 CONCLUDABLE=True 才允许对外说「未发现一阶种子」；
      否则只能说「本阶段已测范围暂未入围 / 覆盖未完成 / 预算暂停」。

三个判断
    HAS_RESULTS  有有效结果（分子>0）
    COMPLETE     清单内所有计划作业都有有效结果（字段×机制全覆盖）
    CONCLUDABLE  在 COMPLETE 基础上，无待补、无重试中、无待核（回执无法对应）

用法
    python tools/coverage.py <tag> [--stage first] [--json]
    python tools/coverage.py --all
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from jobkey import key_of_case, mechanism_family  # noqa: E402

MECH_NAMES = ("level", "rank", "zscore", "reverse", "inverse", "quantile", "normalize",
              "delta", "tsrank", "tszscore", "tsmean", "tsstd", "tsdelay",
              "tsquantile", "tsargmin", "tsargmax", "tsscale", "tssum")
STAGE_METRICS = {"first": ("sharpe", "fitness"),
                 "second": ("sharpe", "fitness"),
                 "third": ("sharpe", "fitness")}


def _load(tag: str) -> tuple[dict, list[dict], dict[str, dict]] | None:
    d = ROOT / "30_runs" / f"wave_{tag}"
    sp, jp, rp = d / "spec.json", d / "jobs.jsonl", d / "results.jsonl"
    if not (sp.exists() and jp.exists()):
        return None
    spec = json.loads(sp.read_text(encoding="utf-8"))
    jobs = [json.loads(x) for x in jp.read_text(encoding="utf-8").splitlines() if x.strip()]
    latest: dict[str, dict] = {}
    if rp.exists():
        for ln in rp.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            try:
                r = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            if r.get("job"):
                latest[r["job"]] = r
    return spec, jobs, latest


def _mechanism(case: dict) -> str:
    """机制族（窗口数字折叠），避免 ts_rank5/22/66 被拆成一堆类别。"""
    return mechanism_family(case.get("note") or "", case)


def _valid(rec: dict | None, stage: str) -> bool:
    """有效 = 有 Alpha + 本阶段指标完整；复用还须证据齐全（源批次/Alpha/作业键）。"""
    if not rec or not rec.get("alpha"):
        return False
    if rec.get("status") not in ("OK", "REUSED"):
        return False
    if not all(rec.get(m) is not None for m in STAGE_METRICS[stage]):
        return False
    if rec.get("status") == "REUSED":
        src = rec.get("reuse_from") or {}
        if not (src.get("batch") and src.get("alpha") and src.get("jobkey")):
            return False
    return True


def analyze(tag: str, stage: str = "first") -> dict:
    got = _load(tag)
    if not got:
        return {"tag": tag, "error": "缺少 spec.json / jobs.jsonl"}
    spec, jobs, latest = got

    planned_fields = list(dict.fromkeys(
        spec.get("fields") or [f for j in jobs for f in (j["case"].get("fields") or [])]))
    # 每字段计划表达式数 / 机制
    plan_by_field: dict[str, set] = defaultdict(set)
    job_field: dict[str, str] = {}
    job_mech: dict[str, str] = {}
    for j in jobs:
        case = j["case"]
        f = (case.get("fields") or ["<none>"])[0]
        jk = key_of_case(spec, case) or f"UNPARSEABLE::{j['job']}"
        job_field[j["job"]] = f
        job_mech[j["job"]] = _mechanism(case)
        plan_by_field[f].add(jk)

    valid_jobs, pending_jobs, retry_jobs, unverifiable = [], [], [], []
    done_keys: set[str] = set()
    for j in jobs:
        rec = latest.get(j["job"])
        case = j["case"]
        jk = key_of_case(spec, case)
        if jk is None:
            unverifiable.append(j["job"])
            continue
        if _valid(rec, stage):
            valid_jobs.append(j["job"])
            done_keys.add(jk)
        elif rec is None:
            pending_jobs.append(j["job"])
        elif rec.get("status") in ("REJECTED", "NO_ALPHA", "ERROR"):
            retry_jobs.append(j["job"])
        else:
            pending_jobs.append(j["job"])

    # 字段级：完整完成 = 该字段计划内所有键都有有效结果
    field_done, field_touched = {}, {}
    for f, keys in plan_by_field.items():
        hit = keys & done_keys
        field_touched[f] = len(hit)
        field_done[f] = (len(hit) == len(keys))

    # 机制覆盖
    mech_plan: dict[str, set] = defaultdict(set)
    mech_done: dict[str, set] = defaultdict(set)
    for j in jobs:
        jk = key_of_case(spec, j["case"])
        if jk is None:
            continue
        m = job_mech[j["job"]]
        mech_plan[m].add(jk)
        if _valid(latest.get(j["job"]), stage):
            mech_done[m].add(jk)

    total_planned = sum(len(v) for v in plan_by_field.values())
    has_results = len(valid_jobs) > 0
    complete = (len(done_keys) == total_planned) and total_planned > 0
    concludable = complete and not pending_jobs and not retry_jobs and not unverifiable

    # 种子统计：完成 ≠ 没种子。按本批 spec.target 分别计正向与负向（待取反）
    t = spec.get("target") or {}
    smin = float(t.get("sharpe_min", 1.58))
    fmin = float(t.get("fitness_min", 1.0))
    seeds_pos, seeds_neg = [], []
    for j in valid_jobs:
        rec = latest.get(j) or {}
        sh, fi = rec.get("sharpe"), rec.get("fitness")
        if sh is None or fi is None:
            continue
        if sh >= smin and fi >= fmin:
            seeds_pos.append(j)
        elif sh <= -smin and fi <= -fmin:
            seeds_neg.append(j)

    # 方向快筛按字段和轴报告，旧批次缺轴标签时继续使用原机制报表。
    axes = {}
    pos_set, neg_set = set(seeds_pos), set(seeds_neg)
    valid_set = set(valid_jobs)
    for job in jobs:
        axis = job["case"].get("signal_axis")
        if not axis:
            continue
        jid = job["job"]
        stats = axes.setdefault(job_field[jid], {}).setdefault(
            axis, {"planned": 0, "valid": 0, "positive": 0, "negative": 0})
        stats["planned"] += 1
        stats["valid"] += jid in valid_set
        stats["positive"] += jid in pos_set
        stats["negative"] += jid in neg_set

    return {
        "tag": tag, "stage": stage, "region": spec.get("region"),
        "universe": spec.get("universe"), "delay": spec.get("settings", {}).get("delay"),
        "fields_planned": len(planned_fields),
        "fields_complete": sum(1 for v in field_done.values() if v),
        "fields_touched": sum(1 for v in field_touched.values() if v),
        "exprs_planned": total_planned,
        "exprs_valid": len(done_keys),
        "mech_plan": {k: len(v) for k, v in mech_plan.items()},
        "mech_done": {k: len(v) for k, v in mech_done.items()},
        "pending": len(pending_jobs), "retry": len(retry_jobs),
        "unverifiable": len(unverifiable),
        "HAS_RESULTS": has_results, "COMPLETE": complete, "CONCLUDABLE": concludable,
        "signal_axes": axes,
        "seeds_pos": len(seeds_pos), "seeds_neg": len(seeds_neg),
        "seeds": [{"job": j, "alpha": (latest.get(j) or {}).get("alpha"),
                    "sharpe": (latest.get(j) or {}).get("sharpe"),
                    "fitness": (latest.get(j) or {}).get("fitness"),
                    "direction": "+" if j in seeds_pos else "-"} for j in seeds_pos + seeds_neg],
        "conclusion": _conclusion(spec, has_results, complete, concludable,
                                  len(pending_jobs), len(retry_jobs), len(unverifiable),
                                  len(seeds_pos), len(seeds_neg)),
    }


def _conclusion(spec, has, complete, concludable, pend, retry, unver,
                n_pos=0, n_neg=0) -> str:
    """pend/retry/unver 均为**计数**（不是列表）。"""
    rng = (f"{spec.get('region')}/{spec.get('universe')}/"
           f"delay={spec.get('settings', {}).get('delay')}")
    if not has:
        if pend:
            return f"技术待补：{rng} 尚无有效结果（待补 {pend} 条），不能下结论"
        return f"技术待补：{rng} 无有效结果，检查回执后补跑"
    if concludable:
        if n_pos or n_neg:
            return (f"可下结论：{rng} 覆盖已完成，**发现种子** 正向 {n_pos}／负向 {n_neg}（待取反复测）"
                    f" → 下一步 FULL 复核与 PC/SC 抽查")
        return f"可下结论：{rng} 指定字段与模板范围内未发现种子"
    gaps = []
    if not complete:
        gaps.append("字段/机制覆盖未完成")
    if pend:
        gaps.append(f"待补 {pend}")
    if retry:
        gaps.append(f"可重试失败 {retry}")
    if unver:
        gaps.append(f"回执待核 {unver}")
    return f"覆盖未完成：{rng} 已测范围暂未入围（{'；'.join(gaps)}）"


def report(rep: dict) -> str:
    if rep.get("error"):
        return f"{rep['tag']}: {rep['error']}"
    mech = ", ".join(f"{k}:{rep['mech_done'].get(k, 0)}/{v}"
                     for k, v in rep["mech_plan"].items())
    lines = [
        f"[{rep['tag']}] {rep['region']}/{rep['universe']} stage={rep['stage']}",
        f"  字段：完整完成 {rep['fields_complete']}/{rep['fields_planned']}"
        f"，已触达 {rep['fields_touched']}/{rep['fields_planned']}",
        f"  表达式：有效 {rep['exprs_valid']}/{rep['exprs_planned']}",
        f"  机制覆盖：{mech or '未记录'}",
        f"  待补 {rep['pending']}｜可重试 {rep['retry']}｜回执待核 {rep['unverifiable']}",
        f"  种子：正向 {rep.get('seeds_pos', 0)}｜负向待取反 {rep.get('seeds_neg', 0)}",
        f"  判断：HAS_RESULTS={rep['HAS_RESULTS']}  COMPLETE={rep['COMPLETE']}  "
        f"CONCLUDABLE={rep['CONCLUDABLE']}",
        f"  结论：{rep['conclusion']}",
    ]
    labels = {"level": "原值", "cross_section": "截面", "time_series": "时序"}
    for field, axes in rep.get("signal_axes", {}).items():
        parts = []
        for axis, stats in axes.items():
            parts.append(f"{labels.get(axis, axis)} {stats['valid']}/{stats['planned']}"
                         f"（正 {stats['positive']} / 负 {stats['negative']}）")
        lines.append(f"  {field}：{'；'.join(parts)}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tag", nargs="?")
    ap.add_argument("--stage", default="first", choices=["first", "second", "third"])
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.all:
        tags = sorted(p.name.replace("wave_", "") for p in (ROOT / "30_runs").glob("wave_*")
                      if (p / "spec.json").exists())
    elif a.tag:
        tags = [a.tag]
    else:
        print("需要 tag 或 --all")
        return 2

    out = []
    for t in tags:
        rep = analyze(t, a.stage)
        out.append(rep)
        if not a.json:
            print(report(rep))
            print()
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
