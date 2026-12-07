# -*- coding: utf-8 -*-
"""把之前用 ts_delta 扫过的数据集，改成「水平算子 + 官方预处理 + 市值桶」重扫一遍。

为什么
    2026-11-14 那轮扫描对每个字段都用 `ts_delta(F,5)`，而当天下午已证明
    存量型字段（风险、情绪、热度、持仓）用差分等于毁信号。
    ⇒ 那轮「全灭」的结论不可信，必须用水平算子重测。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BATCH = ROOT / "20_batches"
TAGS = ["my_sw0.json", "my_sw10.json", "my_sw20.json", "my_sw30.json"]
GROUP = "densify(bucket(rank(cap),range='0.1,1,0.1'))"

SETTINGS = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 4, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}


def main() -> int:
    pairs = set()
    for name in TAGS:
        p = BATCH / name
        if not p.exists():
            continue
        spec = json.loads(p.read_text(encoding="utf-8"))
        for c in spec["cases"]:
            pairs.add((c["dataset"], c["fields"][0]))

    cases = []
    for i, (ds, fld) in enumerate(sorted(pairs), 1):
        expr = f"group_rank(winsorize(ts_backfill({fld},120),std=4),{GROUP})"
        cases.append({"tag": f"L{i}", "dataset": ds, "fields": [fld], "expr": expr,
                      "note": f"{ds} · 水平 + 预处理 + 市值桶"})

    spec = {
        "tag": "resweep_level", "research_id": "R20261116_005", "created": "2026-11-16",
        "theme": "USA/D1 Turnover 15-30%", "region": "USA", "universe": "TOP3000",
        "delay": 1, "allow_same_expr": True, "strict_single_dataset": True,
        "settings": SETTINGS,
        "fields": [f for _, f in sorted(pairs)],
        "cases": cases,
        "target": {"channel": "REGULAR", "sharpe_min": 1.0, "fitness_min": 0.0,
                   "tvr_range": [0.0, 1.0]},
        "stop_rules": ["水平算子最高 |sh| >= 1.0 才算活；之前 ts_delta 判死作废"],
    }
    out = BATCH / "resweep_level.json"
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"written {out}，{len(cases)} 条")
    for c in cases[:6]:
        print("  ", c["tag"], c["dataset"], c["fields"][0][:40])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
