"""分层探针生成：按 alphaCount 分档抽取字段，每字段 5 个方向探针（与原值/截面/时序对照）。

为什么需要它
    stage1.py 的默认选字段限定 alphaCount 11~20；
    但部分数据集该档几乎为空（如 twitter_sentiment_l2 只有 1 个），
    此时应按 0 / 1-2 / 3-5 / 6-10 分层抽样作对照，而不是空手而归。

复用 stage1 的探针定义，口径完全一致（5 条/字段，带 signal_axis）。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sqlite3
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from stage1 import BASE, TARGET, make_cases  # noqa: E402

BANDS = {"b0": (0, 0), "b12": (1, 2), "b35": (3, 5), "b610": (6, 10), "b1120": (11, 20)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--per-band", default="b12:55", help="例如 b12:55 或 b0:10,b610:4")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--research-id", required=True)
    ap.add_argument("--theme", default="stage1_fast")
    a = ap.parse_args()

    used = set()
    p = pathlib.Path("foundation/used_fields.txt")
    if p.exists():
        used = {ln.strip() for ln in p.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.startswith("#")}

    tested = set()
    idx = pathlib.Path("foundation/traversed_index.tsv")
    if idx.exists():
        for ln in idx.read_text(encoding="utf-8").splitlines()[1:]:
            parts = ln.split("\t")
            if len(parts) >= 4 and parts[1] == a.dataset:
                try:
                    if int(parts[3] or 0) > 0:
                        tested.add(parts[2])
                except ValueError:
                    continue

    con = sqlite3.connect("foundation/field_meta.sqlite")
    picked = []
    for spec in a.per_band.split(","):
        band, n = spec.split(":")
        lo, hi = BANDS[band]
        want = int(n)
        rows = con.execute(
            "SELECT field, type, alphas FROM field_meta WHERE region='USA' AND dataset=? "
            "AND sec_cov>=0.9 AND alphas BETWEEN ? AND ? AND type IN ('MATRIX','VECTOR') "
            "ORDER BY created DESC, alphas DESC, field", (a.dataset, lo, hi)).fetchall()
        got = [(f, t, al) for f, t, al in rows if f not in used and f not in tested][:want]
        print(f"  {band}: 可用 {len(rows)}，取 {len(got)}")
        picked += [(a.dataset, f, t, al) for f, t, al in got]
    con.close()

    if not picked:
        print("无可铺字段（可能已全部测过）")
        return 1
    cases = make_cases(picked, "fast")
    spec = {
        "tag": a.tag, "research_id": a.research_id, "created": "2026-11-20",
        "theme": a.theme, "region": "USA", "universe": "TOP3000", "delay": 1,
        "allow_same_expr": True, "strict_single_dataset": True,
        "settings": BASE, "fields": [f for _, f, _, _ in picked], "cases": cases,
        "target": TARGET,
        "stop_rules": [
            "每字段 5 条方向探针（原值/截面/时序×3），先铺满字段再扩窗",
            "零种子只说明本轮探针未达标，不对数据集下结论",
        ],
    }
    out = pathlib.Path(f"20_batches/{a.tag}.json")
    if out.exists():
        print(f"{out} 已存在，换 --tag")
        return 1
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"字段 {len(picked)} 个 × 5 探针 = {len(cases)} 条 → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
