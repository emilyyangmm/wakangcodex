# -*- coding: utf-8 -*-
"""找「少人碰过」的字段：u 小 && alphas 少，按金字塔倍数排序。

口径（重要）
    u = 使用人数，a = 引用该字段的 alpha 数（全平台）。
    · **上架很久、u 仍为 0** 的字段，大概率是没信号，不是金矿 —— 用户 2026-11-13 的判断。
    · 所以不追"完全 0"，用 **u ≤ N 且 a = 0** 作为"少人碰过但值得试"的口径。
    · 再按 `pm`（金字塔倍数）排序：倍数高 + 少人碰 = 性价比最高。

用法
    python tools/u0_scan.py                      # 主题数据集
    python tools/u0_scan.py --datasets all
    python tools/u0_scan.py --max-users 10 --sample 5
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "fields.sqlite"

THEME_DATASETS = [
    "cre_exposure_model", "equity_forum_data", "news_sentiment_nlp", "event_relation",
    "news_sentiment_dl", "other546", "earnings_risk", "forward_beta_risk",
    "finnews_nlp_scores", "other250", "other545", "insider_feats", "board_network",
    "event_stock_model", "other623", "forum_sentiment", "price_signal_dl",
    "model140", "model313", "other635",
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datasets", default="theme", help="theme | all")
    ap.add_argument("--region", default="USA")
    ap.add_argument("--type", default="ALL", choices=["ALL", "MATRIX", "VECTOR"])
    ap.add_argument("--min-cov", type=float, default=0.9)
    ap.add_argument("--max-users", type=int, default=5)
    ap.add_argument("--max-alphas", type=int, default=0)
    ap.add_argument("--sample", type=int, default=4)
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args(argv)

    con = sqlite3.connect(DB)
    tclause = "" if a.type == "ALL" else " AND type=?"
    targs = () if a.type == "ALL" else (a.type,)
    base = (f"region=? AND cov>=? AND users<=? AND alphas<=?{tclause}",)
    baseargs = (a.region, a.min_cov, a.max_users, a.max_alphas, *targs)

    if a.datasets == "theme":
        ds_list = THEME_DATASETS
    else:
        ds_list = [r[0] for r in con.execute(
            f"SELECT DISTINCT ds FROM fields WHERE {base[0]}", baseargs) if r[0]]

    rows = []
    for ds in ds_list:
        n = con.execute(
            f"SELECT COUNT(*) FROM fields WHERE {base[0]} AND ds=?", (*baseargs, ds)).fetchone()[0]
        pm = con.execute(
            f"SELECT MAX(pm) FROM fields WHERE {base[0]} AND ds=?", (*baseargs, ds)).fetchone()[0]
        if n:
            rows.append((ds, n, pm or 0))

    rows.sort(key=lambda x: (-x[2], -x[1]))
    print(f"口径：{a.region} / cov≥{a.min_cov} / u≤{a.max_users} / a≤{a.max_alphas} / {a.type}\n")
    print(f"{'dataset':<28}{'可用字段':>8}{'最大pm':>8}")
    for ds, n, pm in rows[: a.top]:
        print(f"{ds:<28}{n:>8}{pm:>8.2f}")

    print("\n=== 候选（按 pm 与覆盖排序）===")
    for ds, n, pm in rows[: min(10, a.top)]:
        fs = con.execute(
            f"SELECT field, type, ROUND(cov,3), users, alphas FROM fields WHERE {base[0]} "
            f"AND ds=? ORDER BY pm DESC, cov DESC, field LIMIT ?",
            (*baseargs, ds, a.sample)).fetchall()
        print(f"\n[{ds}] {n} 个可用，pm={pm:.2f}")
        for f, t, cov, u, al in fs:
            print(f"   {f:<48}{t:<8}{cov}  u={u} a={al}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
