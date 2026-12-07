# -*- coding: utf-8 -*-
"""从 366k 字段索引 JSON 构建可查询的 SQLite 库。

源文件（只读，不修改）：
    C:/Users/杨文新/Desktop/挖矿052/阿尔法/_fields_366k_index.json
结构：{region: {field_id: {type, cat, ds, cov, u, a, pm}}}

产出：
    foundation/fields.sqlite
    foundation/operators.json / operators.md（从项目内算子表复制生成）

用法：
    python tools/build_foundation.py
    python tools/build_foundation.py --src <另一个索引.json>
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOUNDATION = ROOT / "foundation"

DEFAULT_INDEX = Path(r"C:\Users\杨文新\Desktop\挖矿052\阿尔法\_fields_366k_index.json")
DEFAULT_OPS = Path(r"E:\我的项目\8挖矿项目\wqb-mining\tracking\codex_operators.json")

SCHEMA = """
CREATE TABLE fields (
    region  TEXT NOT NULL,   -- USA / GLB / IND / HKG ...（含 *_D0 等 scope）
    field   TEXT NOT NULL,   -- Field ID
    type    TEXT,            -- MATRIX / VECTOR / GROUP / SYMBOL / UNIVERSE
    cat     TEXT,            -- pv / fundamental / analyst / model / other ...
    ds      TEXT,            -- Dataset ID
    cov     REAL,            -- 证券覆盖率
    users   INTEGER,         -- 使用人数 u
    alphas  INTEGER,         -- Alpha 数 a
    pm      REAL,            -- pyramid multiplier
    PRIMARY KEY (region, field)
);
CREATE INDEX idx_fields_field ON fields(field);
CREATE INDEX idx_fields_ds    ON fields(ds);
CREATE INDEX idx_fields_type  ON fields(type);
CREATE INDEX idx_fields_users ON fields(users);

-- 热门/拥挤视图：直接看「字段在目标区是否已被挖烂」
CREATE VIEW v_crowding AS
SELECT region, field, type, ds, cov, users, alphas, pm
FROM fields
WHERE type = 'MATRIX';

CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""


def build_fields(src: Path, out: Path) -> tuple[int, int]:
    raw = json.loads(src.read_text(encoding="utf-8"))
    if out.exists():
        out.unlink()
    con = sqlite3.connect(out)
    con.executescript(SCHEMA)
    rows = []
    n_regions = 0
    for region, pool in raw.items():
        if not isinstance(pool, dict):
            continue
        n_regions += 1
        for fid, meta in pool.items():
            if not isinstance(meta, dict):
                continue
            rows.append((
                region, fid, meta.get("type"), meta.get("cat"), meta.get("ds"),
                meta.get("cov"), meta.get("u"), meta.get("a"), meta.get("pm"),
            ))
    con.executemany(
        "INSERT OR REPLACE INTO fields VALUES (?,?,?,?,?,?,?,?,?)", rows
    )
    con.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", [
        ("source", str(src)),
        ("built_at", datetime.now().isoformat(timespec="seconds")),
        ("records", str(len(rows))),
        ("regions", str(n_regions)),
    ])
    con.commit()
    # 汇总表
    summary = con.execute(
        "SELECT region, COUNT(*), SUM(type='MATRIX'), SUM(type='VECTOR'), SUM(type='GROUP') "
        "FROM fields GROUP BY region ORDER BY 2 DESC"
    ).fetchall()
    con.close()
    print(f"[fields] {len(rows)} 条 / {n_regions} 个 region -> {out}")
    print(f"{'region':<12}{'fields':>9}{'MATRIX':>9}{'VECTOR':>9}{'GROUP':>8}")
    for r in summary:
        print(f"{r[0]:<12}{r[1]:>9}{r[2] or 0:>9}{r[3] or 0:>9}{r[4] or 0:>8}")
    return len(rows), n_regions


def build_operators(src: Path) -> int:
    ops = json.loads(src.read_text(encoding="utf-8"))
    if isinstance(ops, dict):  # 兼容 {"operators": [...]}
        ops = ops.get("operators") or list(ops.values())
    clean = []
    for o in ops:
        if not isinstance(o, dict) or not o.get("name"):
            continue
        clean.append({
            "name": o["name"],
            "definition": (o.get("definition") or "").strip(),
            "description": (o.get("description") or "").strip(),
            "scope": o.get("scope") or [],
        })
    clean.sort(key=lambda x: x["name"])
    (FOUNDATION / "operators.json").write_text(
        json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# 算子目录（自动生成，勿手改）",
        "",
        f"- 来源：`{src}`",
        f"- 生成时间：{datetime.now().isoformat(timespec='seconds')}",
        f"- 数量：**{len(clean)}**",
        "",
        "> scope 只有 `REGULAR` 的算子在常规 Alpha 里可用；标 `COMBO` 的不能用于常规挖矿。",
        "",
        "| 算子 | 签名 | scope | 说明（截断） |",
        "|---|---|---|---|",
    ]
    for o in clean:
        sig = o["definition"].replace("|", "\\|")
        desc = o["description"].replace("|", "\\|").replace("\n", " ")[:60]
        lines.append(f"| `{o['name']}` | `{sig}` | {','.join(o['scope'])} | {desc} |")
    (FOUNDATION / "operators.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[operators] {len(clean)} 个 -> foundation/operators.json + operators.md")
    return len(clean)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(DEFAULT_INDEX))
    ap.add_argument("--ops", default=str(DEFAULT_OPS))
    ap.add_argument("--skip-fields", action="store_true")
    ap.add_argument("--skip-ops", action="store_true")
    a = ap.parse_args(argv)

    FOUNDATION.mkdir(parents=True, exist_ok=True)
    if not a.skip_fields:
        src = Path(a.src)
        if not src.exists():
            print(f"❌ 找不到字段索引：{src}", file=sys.stderr)
            return 2
        build_fields(src, FOUNDATION / "fields.sqlite")
    if not a.skip_ops:
        src = Path(a.ops)
        if not src.exists():
            print(f"⚠️ 找不到算子表：{src}，跳过", file=sys.stderr)
        else:
            build_operators(src)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
