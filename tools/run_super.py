# -*- coding: utf-8 -*-
"""跑一条 SuperAlpha（SUPER）。

平台结构（从 `wp9a2rZ1` 反查）：
    type = "SUPER"
    settings.selectionHandling / selectionLimit
    顶层 selection = "in(tags, \"TAG\")"
    顶层 combo     = "1"（等权）

用法
    python tools/run_super.py --tag AQP202611 --limit 3
    python tools/run_super.py --tag AQP202611 --limit 3 --decay 4
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--limit", type=int, default=10, help="平台最小值 10")
    ap.add_argument("--combo", default="1")
    ap.add_argument("--selection-file", default=None,
                    help="从文件读取 selection 表达式（避免命令行吞掉引号）")
    ap.add_argument("--selection-raw", default=None,
                    help="直接给 selection 表达式（覆盖 --tag），用于加排除条件")
    ap.add_argument("--region", default="USA")
    ap.add_argument("--universe", default="TOP3000")
    ap.add_argument("--decay", type=int, default=4)
    ap.add_argument("--neutralization", default="STATISTICAL")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.selection_file:
        a.selection_raw = Path(a.selection_file).read_text(encoding="utf-8-sig").strip()

    settings = {
        "instrumentType": "EQUITY", "region": a.region, "universe": a.universe,
        "delay": 1, "decay": a.decay, "neutralization": a.neutralization,
        "truncation": 0.08, "pasteurization": "ON", "unitHandling": "VERIFY",
        "nanHandling": "ON", "selectionHandling": "POSITIVE",
        "selectionLimit": a.limit, "maxTrade": "ON", "language": "FASTEXPR",
        "startDate": "2014-01-01", "endDate": "2023-12-31",
        "componentActivation": "IS", "simulationMode": "FULL", "visualization": False,
    }
    payload = {
        "type": "SUPER",
        "settings": settings,
        "selection": (a.selection_raw or f'in(tags, "{a.tag}")'),
        "combo": a.combo,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if a.dry_run:
        return 0

    c = BrainClient(); c.login()
    res = c.multi_simulate([payload], verbose=True)
    print("返回:", json.dumps(res, ensure_ascii=False)[:400])
    aid = (res[0] if res else {}).get("alpha_id")
    if not aid:
        print("未拿到 alpha_id，提交可能失败")
        return 1
    (ROOT / "30_runs").mkdir(exist_ok=True)
    (ROOT / "30_runs" / f"_sa_{a.tag}_{a.limit}.json").write_text(
        json.dumps({"aid": aid, "payload": payload}, ensure_ascii=False, indent=2), encoding="utf-8")

    time.sleep(8)
    for _ in range(30):
        r = c.get(f"{API}/alphas/{aid}")
        if r.status_code == 200:
            d = r.json()
            is_ = d.get("is") or {}
            if is_.get("sharpe") is not None:
                print(f"\n{aid}  sh={is_.get('sharpe')} fit={is_.get('fitness')} "
                      f"tvr={is_.get('turnover')} status={d.get('status')}")
                checks = is_.get("checks") or []
                for x in checks:
                    if x.get("result") in ("FAIL", "WARNING"):
                        print(f"   {x.get('name'):<32}{x.get('result'):<9}{x.get('value')} / {x.get('limit')}")
                return 0
        time.sleep(10)
    print("指标还没出来，稍后用 collect 再收")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
