# -*- coding: utf-8 -*-
"""建 ASI/D1 Power Pool 计划（主回测器第二个计划，2 槽，跟 USA 主线并行）。

做法
    按官方 Workshop 03 推荐的非 model 数据集（fundamental23 / fundamental17 / analyst69 / shortinterest3 /
    imbalance5），从平台实时拉 ASI / MINVOL1M / D1 的字段，去掉低覆盖、黑名单，
    每个数据集按 Alpha 数从少到多取，数据集轮转排队，写 30_runs/smart_<name>/plan.json。
    计划带 profile = power_pool：
      · 设置：MINVOL1M、SLOW 中性化、maxTrade ON、decay 4、一阶 QUICK
      · 一阶 5 种形态 + 3 种 country 分组形态；≤8 个算子、≤3 个字段，超了不投
      · 分组用 country/exchange/market/industry/…；调中性化试 COUNTRY / INDUSTRY（不试 STATISTICAL）
      · 终审：Sharpe ≥ 1.0（PP 线），PC 只记录不卡，读提交检查里的 Robust Universe 和日本稳健性
    每日付费上限写进计划（--daily-cap，默认 600），和 USA 主线、WorkBuddy 一起分 5000。

用法（项目根目录，需要联网）
    .\\py.cmd -u tools\\asi_pp_plan.py --dry-run
    .\\py.cmd -u tools\\asi_pp_plan.py --daily-cap 600
然后启动（双击 启动ASI回测.bat，或）：
    .\\py.cmd -u tools\\smart_watchdog.py --name asi_pp --slots 2
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tools"))
from brain_client import BrainClient  # noqa: E402
import smart_policy as P  # noqa: E402
from free_fields import blacklist  # noqa: E402
from stage1 import BASE  # noqa: E402

API = "https://api.worldquantbrain.com"
DATASETS = ("fundamental23", "fundamental17", "analyst69", "shortinterest3", "imbalance5")


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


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
    ap.add_argument("--name", default="asi_pp")
    ap.add_argument("--datasets", default=",".join(DATASETS))
    ap.add_argument("--universe", default="MINVOL1M")
    ap.add_argument("--min-coverage", type=float, default=0.6)
    ap.add_argument("--per-dataset", type=int, default=200)
    ap.add_argument("--daily-cap", type=int, default=600, help="这个计划每天最多占多少付费额度")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="计划已存在时覆盖（会丢掉旧计划的进度，慎用）")
    a = ap.parse_args(argv)
    run_dir = ROOT / "30_runs" / f"smart_{a.name}"
    if (run_dir / "plan.json").exists() and not a.force and not a.dry_run:
        sys.exit(f"{run_dir / 'plan.json'} 已存在。要重建先加 --force（旧进度会作废）。")
    region, delay = "ASI", 1
    # 2026-11-26：simulationMode 继承 stage1.BASE（已是 FULL）。原来这里硬编码 QUICK 覆盖了 BASE，
    # 而 maxTrade=ON 在 QUICK 下不生效，会让 ASI 的结论偏乐观。
    settings = {**BASE, "region": region, "universe": a.universe, "delay": delay, "decay": 4,
                "neutralization": "SLOW", "truncation": 0.08, "maxTrade": "ON"}
    c = BrainClient()
    c.login()
    black = blacklist()
    by_ds, report = {}, []
    for ds in [x.strip() for x in a.datasets.split(",") if x.strip()]:
        if P.MODEL_LIKE.search(ds):
            log(f"{ds}：model 类，按规则跳过")
            continue
        rows = live_fields(c, ds, region, a.universe, delay)
        keep = []
        for r in rows:
            fid, ftype, cov = r.get("id"), r.get("type"), r.get("coverage")
            if ftype not in ("MATRIX", "VECTOR") or not fid or fid in black:
                continue
            if cov is not None and cov < a.min_coverage:
                continue
            keep.append({"dataset": ds, "field": fid, "type": ftype, "alphas": r.get("alphaCount"),
                         "users": r.get("userCount"), "coverage": cov,
                         "category": ((r.get("category") or {}).get("id") or "").lower(), "source": "asi_pp"})
        keep.sort(key=lambda f: ((f["alphas"] or 0), -(f["coverage"] or 0), f["field"]))
        by_ds[ds] = keep[:a.per_dataset]
        report.append((ds, len(rows), len(by_ds[ds])))
        log(f"  {ds}：平台 {len(rows)} 个字段，覆盖率 ≥ {a.min_coverage} 的取 {len(by_ds[ds])} 个")
    fields, pools = [], {ds: list(v) for ds, v in by_ds.items()}
    while any(pools.values()):
        for ds in list(pools):
            if pools[ds]:
                fields.append(pools[ds].pop(0))
    if not fields:
        sys.exit("一个字段都没拉到，没有建计划。")
    plan = {"name": a.name, "created": datetime.now().astimezone().isoformat(timespec="seconds"),
            "from_plan": "asi_pp_plan", "profile": "power_pool", "daily_cap": a.daily_cap,
            "theme": "ASI/D1 Power Pool 2026-11-23 ~ 2026-12-20",
            "settings": settings, "band": [0.08, 0.30], "theme_weight": 0.5,
            "fields": fields, "dataset_fields": by_ds, "arm_priors": {}, "excluded": {}}
    log(f"共 {len(fields)} 个字段（{len(by_ds)} 个数据集轮转）；每日付费上限 {a.daily_cap}")
    if a.dry_run:
        for f in fields[:10]:
            print(f"  {f['dataset']:<16} {f['field']:<44} {f['type']:<7} Alpha 数 {f['alphas']}  覆盖 {f['coverage']}")
        log("--dry-run：没有写计划。")
        return 0
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"已写 {run_dir / 'plan.json'}。启动：双击 启动ASI回测.bat")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
