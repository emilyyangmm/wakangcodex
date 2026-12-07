# -*- coding: utf-8 -*-
"""按用户标准给跨区字段排序：2 区交集 + 甜点区 + 最新 + 蓝海。

用法
    python tools/ra_rank_fields.py            # 预览 top 50
    python tools/ra_rank_fields.py --top 100
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "foundation" / "field_meta.sqlite"
OTHERS = ("EUR", "ASI", "GLB", "AMR", "CHN", "HKG", "KOR")


def load():
    con = sqlite3.connect(DB)
    ph = ",".join("?" * len(OTHERS))
    sql = f"""
    SELECT u.field, u.dataset, u.type, u.alphas, u.users, u.created, u.sec_cov,
           group_concat(o.region) AS regions
      FROM field_meta u
      JOIN field_meta o ON o.field = u.field
                       AND o.region IN ({ph}) AND o.sec_cov >= 0.9
     WHERE u.region = 'USA' AND u.sec_cov >= 0.9
       AND u.type IN ('MATRIX','VECTOR')
       AND u.dataset IS NOT NULL
       AND lower(coalesce(u.category,'')) != 'model'
     GROUP BY u.field
    """
    rows = con.execute(sql, OTHERS).fetchall()
    con.close()
    out = []
    for field, ds, ftype, alphas, users, created, cov, regions in rows:
        out.append({
            "field": field, "dataset": ds, "type": ftype,
            "alphas": alphas or 0, "users": users or 0,
            "created": created or "", "sec_cov": cov or 0,
            "regions": sorted(set(regions.split(","))) if regions else [],
        })
    return out


def sort_key(f):
    """甜点区优先 → 最新优先 → 蓝海优先 → 覆盖高优先。"""
    return (
        0 if f["alphas"] > 0 else 1,          # 甜点区（有产出）
        "".join(chr(0x10FFFF - ord(c)) for c in f["created"]) if f["created"] else "\uffff",
        f["users"],                            # 蓝海（用户少）
        -f["sec_cov"],
        f["field"],
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=50)
    a = ap.parse_args()
    rows = load()
    rows.sort(key=sort_key)
    sweet = sum(1 for f in rows if f["alphas"] > 0)
    print(f"候选 {len(rows)} 字段｜甜点区(alphas>0) {sweet}｜空白 {len(rows)-sweet}")
    print()
    print(f"{'#':>3} {'field':44s} {'dataset':20s} {'alphas':>6} {'users':>5} {'created':10s} 交集区")
    for i, f in enumerate(rows[: a.top], 1):
        print(f"{i:3d} {f['field'][:44]:44s} {f['dataset'][:20]:20s} "
              f"{f['alphas']:6d} {f['users']:5d} {f['created']:10s} {','.join(f['regions'])}")


if __name__ == "__main__":
    main()
