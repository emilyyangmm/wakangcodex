# -*- coding: utf-8 -*-
"""试水没碰过的类别：每个类别挑 1~2 个没怎么测过的数据集，把字段插到主回测器计划最前面。

为什么
    你已提交的 alpha 只有 Model / PV / Other / Analyst / News 几类，Earnings、Fundamental、Insiders、
    Institutions、Macro、Option、Risk、Sentiment、Short Interest、Social Media 都是 0。
    新类别出一条能交的，金字塔数量就多一个。先每类少量试，看一天就知道哪类好跑。

做法
    1. 用本地字段目录（foundation/field_meta.sqlite）按类别挑数据集：不是 model 类、本地测得最少、字段不太少。
    2. 从平台实时拉这些数据集的字段（名字、类型、覆盖率、Alpha 数），去掉测过的、黑名单、低覆盖，
       每个数据集取 Alpha 数最少的 N 个（PC 风险低）。
    3. 写一条 add_fields 指令给主回测器：这些字段插到计划最前面，**北京时间 13:00 付费额度恢复后**开跑。
       主回测器自带「数据集长期零种子就跳过」（12 个字段没有种子就停），没信号的库不会白烧额度。

用法（项目根目录，需要联网；主回测器要先重启到 2026-11-25 之后的版本）
    .\\py.cmd -u tools\\trial_datasets.py --dry-run        # 只看会挑哪些，不下指令
    .\\py.cmd -u tools\\trial_datasets.py                  # 默认每类 2 个数据集、每个数据集 20 个字段
    .\\py.cmd -u tools\\trial_datasets.py --per-cat 1 --per-dataset 15
结果：40_analysis/trial_datasets_<时间>.md
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tools"))
from brain_client import BrainClient  # noqa: E402
import smart_policy as P  # noqa: E402
from free_fields import blacklist, tested_fields  # noqa: E402

API = "https://api.worldquantbrain.com"
RUNS = ROOT / "30_runs"
EMPTY = ("earnings", "fundamental", "insiders", "institutions", "macro", "option", "risk",
         "sentiment", "shortinterest", "socialmedia", "imbalance")
LABEL = {"earnings": "Earnings", "fundamental": "Fundamental", "insiders": "Insiders",
         "institutions": "Institutions", "macro": "Macro", "option": "Option", "risk": "Risk",
         "sentiment": "Sentiment", "shortinterest": "Short Interest", "socialmedia": "Social Media",
         "imbalance": "Imbalance"}


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def active_name():
    try:
        import smart_watchdog  # noqa: PLC0415
        return smart_watchdog.RUN_NAME
    except Exception:  # noqa: BLE001
        return "usa_d1_ra"


def catalog(region):
    db = ROOT / "foundation" / "field_meta.sqlite"
    by_ds, cat = defaultdict(list), {}
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
        for ds, field, category in con.execute(
                "SELECT dataset, field, category FROM field_meta WHERE region=? AND type IN ('MATRIX','VECTOR')",
                (region,)):
            if ds:
                by_ds[ds].append(field)
                cat[ds] = (category or "").lower()
    return by_ds, cat


def live_fields(c, ds, region, universe, delay):
    out, off = [], 0
    while True:
        params = {"instrumentType": "EQUITY", "region": region, "delay": delay, "universe": universe,
                  "limit": 50, "offset": off, "dataset.id": ds}
        for attempt in range(6):
            r = c.get(f"{API}/data-fields", params)
            if r.status_code == 401:
                c.login()
                continue
            if r.status_code == 429:
                time.sleep(5 + attempt * 3)
                continue
            break
        if r.status_code != 200:
            log(f"  {ds}: HTTP {r.status_code}，跳过")
            return out
        j = r.json()
        page = j.get("results") or []
        out += page
        off += 50
        if not page or off >= j.get("count", 0):
            return out
        time.sleep(0.05)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--categories", default=",".join(EMPTY))
    ap.add_argument("--per-cat", type=int, default=2, help="每个类别挑几个数据集")
    ap.add_argument("--per-dataset", type=int, default=20, help="每个数据集最多几个字段")
    ap.add_argument("--min-fields", type=int, default=2, help="数据集至少几个字段")
    ap.add_argument("--min-coverage", type=float, default=0.3)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    name = active_name()
    run_dir = RUNS / f"smart_{name}"
    plan = json.loads((run_dir / "plan.json").read_text(encoding="utf-8"))
    st = plan.get("settings") or {}
    region, universe, delay = st.get("region", "USA"), st.get("universe", "TOP3000"), st.get("delay", 1)
    progress = json.loads((run_dir / "progress.json").read_text(encoding="utf-8")) if (run_dir / "progress.json").exists() else {}
    if not a.dry_run and "add_fields" not in (progress.get("directive_ops") or []):
        sys.exit("主回测器还是旧版本，认不出 add_fields 指令。先在面板里「停止 → 启动回测」，过 1 分钟再运行本脚本。"
                 "（或者先加 --dry-run 看会挑哪些）")

    by_ds, cat = catalog(region)
    tested, black = tested_fields(), blacklist()
    in_plan = {(f["dataset"], f["field"]) for f in plan["fields"]}
    wanted = [x.strip().lower() for x in a.categories.split(",") if x.strip()]
    chosen = []
    for category in wanted:
        cands = []
        for ds, fields in by_ds.items():
            if cat.get(ds) != category or P.MODEL_LIKE.search(ds) or len(fields) < a.min_fields:
                continue
            done = sum(1 for f in fields if f in tested)
            cands.append((done / len(fields), -min(len(fields), 300), ds, len(fields), done))
        cands.sort()
        for frac, _, ds, n, done in cands[:a.per_cat]:
            chosen.append({"category": category, "dataset": ds, "catalog": n, "tested": done})
        if not cands:
            log(f"{LABEL.get(category, category)}：目录里没有可用的数据集")
    log(f"挑中 {len(chosen)} 个数据集：" + "、".join(f"{c['dataset']}({LABEL.get(c['category'], c['category'])})" for c in chosen))

    c = BrainClient()
    c.login()
    rows, report = [], []
    for item in chosen:
        live = live_fields(c, item["dataset"], region, universe, delay)
        keep = []
        for r in live:
            fid, ftype, cov = r.get("id"), r.get("type"), r.get("coverage")
            if ftype not in ("MATRIX", "VECTOR") or not fid or fid in tested or fid in black:
                continue
            if cov is not None and cov < a.min_coverage:
                continue
            keep.append({"dataset": item["dataset"], "field": fid, "type": ftype, "alphas": r.get("alphaCount"),
                         "users": r.get("userCount"), "coverage": cov, "category": item["category"]})
        keep.sort(key=lambda f: ((f["alphas"] or 0), -(f["coverage"] or 0), f["field"]))
        keep = keep[:a.per_dataset]
        rows += keep
        item.update(live=len(live), picked=len(keep), in_plan=sum(1 for f in keep if (f["dataset"], f["field"]) in in_plan),
                    alphas=[f["alphas"] for f in keep])
        log(f"  {item['dataset']}：平台 {len(live)} 个字段，取 {len(keep)} 个"
            + (f"（Alpha 数 {min(item['alphas'])}~{max(item['alphas'])}）" if keep else ""))
    free = sum(1 for f in rows if f["alphas"] == 0)
    est = (len(rows) - free) * 5
    log(f"共 {len(rows)} 个字段（其中 {free} 个 Alphas = 0，不占额度）；一阶约 {est} 条付费模拟，"
        f"有种子的再加 FULL 确认和调优。没信号的数据集 12 个字段后自动停。")

    lines = [f"# 试水没碰过的类别 · {datetime.now():%Y-%m-%d %H:%M}", "",
             f"计划 `{name}`；{len(rows)} 个字段插到主计划最前面，北京时间 13:00 付费额度恢复后开跑。", "",
             "| 类别 | 数据集 | 本地目录字段 | 本地已测 | 平台字段 | 这次取 | Alpha 数范围 |", "|---|---|---:|---:|---:|---:|---|"]
    for it in chosen:
        al = it.get("alphas") or []
        lines.append(f"| {LABEL.get(it['category'], it['category'])} | `{it['dataset']}` | {it['catalog']} | {it['tested']} | "
                     f"{it.get('live', 0)} | {it.get('picked', 0)} | {f'{min(al)}~{max(al)}' if al else '-'} |")
    out = ROOT / "40_analysis" / f"trial_datasets_{datetime.now():%Y%m%d_%H%M}.md"
    if a.dry_run:
        print("\n".join(lines))
        log("--dry-run：没有下指令。")
        return 0
    if not rows:
        sys.exit("一个字段都没挑到，没有下指令。")
    d = {"op": "add_fields", "fields": rows, "source": "trial_categories", "front": True, "by": "trial_datasets",
         "note": f"试水没碰过的类别：{len(chosen)} 个数据集 {len(rows)} 个字段",
         "ts": datetime.now().astimezone().isoformat(timespec="seconds")}
    err = P.validate_directive(d)
    if err:
        sys.exit(f"指令校验没过：{err}")
    with (run_dir / "ai" / "directives.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"已下指令（主回测器 30 秒内读到）。清单：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
