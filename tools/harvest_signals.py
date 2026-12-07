# -*- coding: utf-8 -*-
"""把回测器（alpha_machine / overnight_machine）跑出的信号收成候选腿清单。

分工：回测器负责找信号，本工具负责把它们捞出来，供后续用算子组合成 alpha。

用法
    ./py.cmd tools/harvest_signals.py                    # 全部计划
    ./py.cmd tools/harvest_signals.py --plan usa_d1_priority
    ./py.cmd tools/harvest_signals.py --min-sh 1.5 --max-tvr 0.40
    ./py.cmd tools/harvest_signals.py --json 30_runs/_signals.json

输出
    按 Sharpe 降序的表格：字段 / 数据集 / 最佳表达式 / Sharpe / Fit / 换手 / 阶段
    --json 时额外落盘，供组腿脚本直接消费。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "30_runs"
API = "https://api.worldquantbrain.com"


def build_meta(plan_filter: str | None) -> dict[str, dict]:
    """field -> {dataset, users}。field_metadata 只写在 first 阶段文件里，
    其他阶段（group/probe/timing/full）是空的，所以要全局先扫一遍。"""
    meta: dict[str, dict] = {}
    for d in sorted(RUNS.glob("alpha_machine_*")):
        if not d.is_dir() or (plan_filter and plan_filter not in d.name):
            continue
        for p in sorted(d.glob("*.json")):
            if not p.stem.startswith("am_"):
                continue
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            for fld, m in (doc.get("field_metadata") or {}).items():
                if fld not in meta and isinstance(m, dict):
                    meta[fld] = m
    return meta


def iter_trials(plan_filter: str | None, meta: dict[str, dict] | None = None):
    """遍历所有回测器计划目录里的 trial。"""
    meta = meta or {}
    for d in sorted(RUNS.glob("alpha_machine_*")):
        if not d.is_dir():
            continue
        if plan_filter and plan_filter not in d.name:
            continue
        for p in sorted(d.glob("*.json")):
            if not p.stem.startswith("am_"):
                continue
            try:
                doc = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            stage = doc.get("stage") or p.stem.rsplit("_", 1)[-1]
            local = doc.get("field_metadata") or {}
            for fld, cov in (doc.get("field_coverage") or {}).items():
                m = local.get(fld) or meta.get(fld) or {}
                for t in cov.get("trials") or []:
                    if not t.get("alpha") or t.get("sharpe") is None:
                        continue
                    yield {
                        "plan": d.name,
                        "stage": stage,
                        "field": fld,
                        "dataset": m.get("dataset"),
                        "users": m.get("users"),
                        "alpha": t.get("alpha"),
                        "expr": t.get("expr"),
                        "sh": t.get("sharpe"),
                        "fit": t.get("fitness"),
                        "tvr": t.get("turnover"),
                        "status": t.get("status"),
                    }


def enrich_with_checks(rows: list[dict], limit: int) -> list[dict]:
    """给前 limit 条补 2Y / sub / cluster / PC —— 全部走只读端点，不占 /check 额度。

    为什么必须补 2Y
        2026-11-23 踩过的坑：一批 ai_equity_alpha 的 MATRIX 腿全周期 Sharpe 2.0，
        但 2Y Sharpe 是 −0.40~+0.53，近两年已经失效。只看全周期 Sharpe 会误判成好信号。
        单数据集 alpha 免 IS_LADDER，但 **LOW_2Y_SHARPE 是硬门**（1.58）。
    """
    sys.path.insert(0, str(ROOT / "lib"))
    from brain_client import BrainClient  # noqa: E402

    c = BrainClient()
    c.login()
    for r in rows[:limit]:
        d = c.get(f"{API}/alphas/{r['alpha']}").json()
        is_ = d.get("is") or {}
        ch = {k.get("name"): k for k in (is_.get("checks") or [])}
        two = ch.get("LOW_2Y_SHARPE") or {}
        sub = ch.get("LOW_SUB_UNIVERSE_SHARPE") or {}
        clu = ch.get("CLUSTER_TEST") or {}
        lad = ch.get("IS_LADDER_SHARPE") or {}
        r["sh2y"] = two.get("value")
        r["sh2y_result"] = two.get("result")
        r["ladder"] = lad.get("value")
        r["ladder_result"] = lad.get("result")
        r["sub"] = sub.get("value")
        r["sub_result"] = sub.get("result")
        r["cluster"] = clu.get("value")
        # PC：直方图端点，免费
        pc = None
        for _ in range(6):
            resp = c._request("GET", f"{API}/alphas/{r['alpha']}/correlations/prod")
            if resp.text.strip():
                try:
                    recs = resp.json().get("records") or []
                    mx = resp.json().get("max")
                    pc = mx if mx is not None else (
                        max((hi for lo, hi, n in recs if n), default=None))
                except Exception:
                    pc = None
                break
            ra = resp.headers.get("Retry-After")
            time.sleep(min(float(ra), 6) if ra else 3)
        r["pc"] = pc
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=None, help="只收包含该字符串的计划目录")
    ap.add_argument("--min-sh", type=float, default=1.5)
    ap.add_argument("--min-fit", type=float, default=0.0)
    ap.add_argument("--min-tvr", type=float, default=0.10)
    ap.add_argument("--max-tvr", type=float, default=0.40)
    ap.add_argument("--json", default=None, help="另存为 JSON")
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--enrich", type=int, default=0,
                    help="给前 N 条补 2Y/sub/cluster/PC（走只读端点，不占 /check 额度）")
    ap.add_argument("--min-2y", type=float, default=None,
                    help="按 2Y Sharpe 过滤，需配合 --enrich")
    ap.add_argument("--full-only", action="store_true",
                    help="只收 full/decay 阶段（FULL 模式）的结果——只有这些才有 2Y")
    a = ap.parse_args(argv)

    # 同一字段只保留 Sharpe 最高的一次
    best: dict[str, dict] = {}
    meta = build_meta(a.plan)
    for t in iter_trials(a.plan, meta):
        if t["status"] not in ("OK", None):
            continue
        if a.full_only and t["stage"] not in ("full", "decay"):
            continue
        if t["sh"] < a.min_sh or (t["fit"] or 0) < a.min_fit:
            continue
        tvr = t["tvr"] or 0
        if not (a.min_tvr <= tvr <= a.max_tvr):
            continue
        key = t["field"]
        if key not in best or t["sh"] > best[key]["sh"]:
            best[key] = t

    rows = sorted(best.values(), key=lambda x: -x["sh"])

    if a.enrich:
        print(f"补 2Y / sub / PC：前 {a.enrich} 条…", flush=True)
        rows = enrich_with_checks(rows, a.enrich)
        if a.min_2y is not None:
            rows = [r for r in rows if (r.get("sh2y") or -99) >= a.min_2y]
        rows.sort(key=lambda r: -(r.get("sh2y") if r.get("sh2y") is not None else -99))

        def fmt(v, nd):
            return f"{v:.{nd}f}" if v is not None else "—"

        print(f"{'字段':<34}{'数据集':<20}{'Sh':>6}{'2Y':>7}{'ladder':>7}{'sub':>7}{'PC':>7}{'TVR%':>7}  判定")
        no2y = 0
        for r in rows[: a.top]:
            if r.get("sh2y") is None:
                no2y += 1
            verdict = r.get("sh2y_result") or (
                f"ladder {r.get('ladder_result')}" if r.get("ladder") is not None else "未计算")
            print(f"{str(r['field'])[:32]:<34}{str(r['dataset'])[:18]:<20}"
                  f"{r['sh']:>6.2f}{fmt(r.get('sh2y'), 2):>7}{fmt(r.get('ladder'), 2):>7}"
                  f"{fmt(r.get('sub'), 2):>7}{fmt(r.get('pc'), 3):>7}"
                  f"{(r['tvr'] or 0)*100:>7.2f}  {verdict}")
        if no2y:
            print(f"\n⚠ {no2y} 条没有 2Y：LOW_2Y_SHARPE 只出现在**单数据集** alpha 上"
                  f"（免 IS_LADDER、改考 2Y）；混数据集的 alpha 反过来考 IS_LADDER。")
    else:
        print(f"{'字段':<40}{'数据集':<24}{'用户':>5}{'Sh':>6}{'Fit':>6}{'TVR%':>7}  阶段")
        for r in rows[: a.top]:
            print(f"{str(r['field'])[:38]:<40}{str(r['dataset'])[:22]:<24}"
                  f"{str(r['users']):>5}{r['sh']:>6.2f}{(r['fit'] or 0):>6.2f}"
                  f"{(r['tvr'] or 0)*100:>7.2f}  {r['stage']}")

    # 按数据集汇总，看哪个库还有多少未用尽的信号
    agg = defaultdict(lambda: [0, 0.0])
    for r in rows:
        k = r["dataset"] or "?"
        agg[k][0] += 1
        agg[k][1] = max(agg[k][1], r["sh"])
    print(f"\n=== 按数据集（{len(rows)} 个字段过筛）===")
    for k, (n, mx) in sorted(agg.items(), key=lambda x: -x[1][0]):
        print(f"  {str(k)[:34]:<36}{n:>4} 个字段   最高 Sh {mx:.2f}")

    if a.json:
        Path(a.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n→ {a.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
