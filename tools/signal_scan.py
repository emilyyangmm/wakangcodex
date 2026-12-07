# -*- coding: utf-8 -*-
"""扫全部回测条目，逐条读检查项，判「能不能交」。

与 harvest_signals 的区别
    harvest 按字段去重、只看 Sharpe；本工具**不去重**，把每一条回测都过一遍，
    并补齐全套检查项（2Y / ladder / sub / cluster / PC），最后给出判定。

判定口径
    硬门：Sharpe>=1.58、Fitness>=1.0、换手 15~30%、sub 比值>=0.433
    时间稳定性：单数据集看 LOW_2Y_SHARPE>=1.58；混数据集看 IS_LADDER_SHARPE>=1.58
    相关度：PC<=0.70，或 Sharpe 高出对照 10%（PC 无法本地判定，只标数值）
    CONCENTRATED_WEIGHT 必须 PASS（否则是仓位压单票的假信号）

用法
    ./py.cmd tools/signal_scan.py --min-sh 1.58 --tvr 15 30
    ./py.cmd tools/signal_scan.py --limit 40 --csv 40_analysis/signals.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "30_runs"
sys.path.insert(0, str(ROOT / "lib"))
API = "https://api.worldquantbrain.com"


def load_blacklist() -> set[str]:
    p = ROOT / "foundation" / "blacklist.txt"
    if not p.exists():
        return set()
    out = set()
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(line)
    return out


def collect(min_sh: float, min_fit: float, lo: float, hi: float) -> list[dict]:
    bl = load_blacklist()
    seen: dict[str, dict] = {}
    for d in sorted(RUNS.glob("alpha_machine_*")):
        if not d.is_dir():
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
                if fld in bl:
                    continue
                m = local.get(fld) or {}
                for t in cov.get("trials") or []:
                    aid = t.get("alpha")
                    sh = t.get("sharpe")
                    fit = t.get("fitness")
                    tvr = t.get("turnover")
                    if not aid or sh is None or fit is None or tvr is None:
                        continue
                    if t.get("status") not in ("OK", None):
                        continue
                    if sh < min_sh or fit < min_fit or not (lo <= tvr * 100 <= hi):
                        continue
                    if aid in seen:
                        continue
                    seen[aid] = {"alpha": aid, "field": fld, "stage": stage,
                                 "dataset": m.get("dataset"), "users": m.get("users"),
                                 "sh": sh, "fit": fit, "tvr": tvr,
                                 "expr": t.get("expr")}
    return list(seen.values())


def read_checks(rows: list[dict], with_pc: bool) -> None:
    from brain_client import BrainClient

    c = BrainClient()
    c.login()
    for i, r in enumerate(rows, 1):
        d = c.get(f"{API}/alphas/{r['alpha']}").json()
        is_ = d.get("is") or {}
        ch = {k.get("name"): k for k in (is_.get("checks") or [])}
        g = lambda n: (ch.get(n) or {}).get("value")           # noqa: E731
        res = lambda n: (ch.get(n) or {}).get("result")        # noqa: E731
        r["sh_api"] = is_.get("sharpe")
        r["tvr_api"] = is_.get("turnover")
        r["margin"] = is_.get("margin")
        r["sub"] = g("LOW_SUB_UNIVERSE_SHARPE")
        r["sub_res"] = res("LOW_SUB_UNIVERSE_SHARPE")
        r["sh2y"] = g("LOW_2Y_SHARPE")
        r["sh2y_res"] = res("LOW_2Y_SHARPE")
        r["ladder"] = g("IS_LADDER_SHARPE")
        r["ladder_res"] = res("IS_LADDER_SHARPE")
        r["cluster"] = g("CLUSTER_TEST")
        r["conc_res"] = res("CONCENTRATED_WEIGHT")
        r["mode"] = (d.get("settings") or {}).get("simulationMode")
        r["pc"] = None
        if with_pc:
            for _ in range(5):
                resp = c._request("GET", f"{API}/alphas/{r['alpha']}/correlations/prod")
                if resp.text.strip():
                    try:
                        r["pc"] = resp.json().get("max")
                    except Exception:
                        pass
                    break
                ra = resp.headers.get("Retry-After")
                time.sleep(min(float(ra), 6) if ra else 3)
        if i % 10 == 0:
            print(f"  ...已读 {i}/{len(rows)}", flush=True)


def verdict(r: dict) -> str:
    bad = []
    if r["conc_res"] == "FAIL":
        bad.append("集中度")
    if r["sub_res"] == "FAIL":
        bad.append("sub")
    if r.get("sh2y_res") == "FAIL":
        bad.append("2Y")
    if r.get("ladder_res") == "FAIL":
        bad.append("ladder")
    if r.get("pc") is not None and r["pc"] > 0.70:
        bad.append(f"PC{r['pc']:.2f}")
    if not bad:
        return "可交" if r.get("pc") is not None and r["pc"] <= 0.70 else "候选"
    return "废:" + "/".join(bad)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-sh", type=float, default=1.58)
    ap.add_argument("--min-fit", type=float, default=1.0)
    ap.add_argument("--tvr", nargs=2, type=float, default=(15.0, 30.0))
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--no-pc", action="store_true")
    ap.add_argument("--csv", default=None)
    a = ap.parse_args(argv)

    rows = collect(a.min_sh, a.min_fit, a.tvr[0], a.tvr[1])
    print(f"过数值门槛（Sh>={a.min_sh} Fit>={a.min_fit} 换手 {a.tvr[0]}~{a.tvr[1]}%）"
          f"共 {len(rows)} 条，开始读检查项…", flush=True)
    rows.sort(key=lambda r: -r["sh"])
    read_checks(rows[: a.limit], not a.no_pc)

    rows = rows[: a.limit]
    print(f"\n{'alpha':<10}{'字段':<30}{'Sh':>6}{'Fit':>5}{'TVR%':>7}{'mrg':>7}"
          f"{'2Y':>7}{'lad':>6}{'sub':>7}{'PC':>7}  判定")
    for r in rows:
        f = lambda v, n: (f"{v:.{n}f}" if v is not None else "—")  # noqa: E731
        print(f"{r['alpha']:<10}{str(r['field'])[:28]:<30}{r['sh']:>6.2f}{r['fit']:>5.2f}"
              f"{r['tvr']*100:>7.2f}{(r['margin'] or 0)*1e4:>7.2f}"
              f"{f(r.get('sh2y'),2):>7}{f(r.get('ladder'),2):>6}"
              f"{f(r.get('sub'),2):>7}{f(r.get('pc'),3):>7}  {verdict(r)}")

    good = [r for r in rows if verdict(r).startswith(("可交", "候选"))]
    print(f"\n合计 {len(rows)} 条，其中可交/候选 {len(good)} 条")

    if a.csv:
        Path(a.csv).parent.mkdir(parents=True, exist_ok=True)
        keys = ["alpha", "field", "dataset", "users", "stage", "sh", "fit", "tvr", "margin",
                "sh2y", "sh2y_res", "ladder", "ladder_res", "sub", "sub_res", "cluster",
                "conc_res", "pc", "mode", "expr"]
        with open(a.csv, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=keys, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        print(f"→ {a.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
