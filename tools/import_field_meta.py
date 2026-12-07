# -*- coding: utf-8 -*-
"""把 366k 字段 xlsx 导入 sqlite，补上「字段说明」和「创建日期」。

为什么要做
    之前的 `_fields_366k_index.json` 只有 type/cat/ds/cov/u/a/pm，
    **丢了两列最有用的信息**：
      · 字段说明（语义）—— 能按机制找字段，而不是按名字猜
      · 创建日期 —— 能区分"新上架但没人用"和"上架两年还没人用"

产出
    foundation/field_meta.sqlite   表 field_meta，按 (region, field) 唯一

用法
    python tools/import_field_meta.py
    python tools/import_field_meta.py --xlsx "C:/.../WorldQuant_BRAIN_字段全量_366230.xlsx"
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "foundation" / "field_meta.sqlite"
DEFAULT_XLSX = Path(r"C:\Users\杨文新\Desktop\挖矿052\阿尔法\WorldQuant_BRAIN_字段全量_366230.xlsx")

# 表头顺序（2026-10 导出）：序号、Field ID、字段说明、类型、类别、子类、
#                     Dataset ID、地区、证券覆盖、日期覆盖、使用人数、Alpha 数、金字塔倍数、创建日期
COLS = ["seq", "field", "description", "type", "category", "subcategory",
        "dataset", "region", "sec_cov", "date_cov", "users", "alphas", "pm", "created"]

SCHEMA = """
CREATE TABLE field_meta (
    field TEXT, description TEXT, type TEXT, category TEXT, subcategory TEXT,
    dataset TEXT, region TEXT, sec_cov REAL, date_cov REAL,
    users INTEGER, alphas INTEGER, pm REAL, created TEXT,
    PRIMARY KEY (region, field)
);
CREATE INDEX idx_fm_field ON field_meta(field);
CREATE INDEX idx_fm_ds ON field_meta(dataset);
CREATE INDEX idx_fm_created ON field_meta(created);
"""


def norm(v):
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d")
    return v


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xlsx", default=str(DEFAULT_XLSX))
    ap.add_argument("--sheet", default=None, help="工作表名；默认取第 2 张（全量字段）")
    ap.add_argument("--sheet-index", type=int, default=1)
    a = ap.parse_args(argv)

    src = Path(a.xlsx)
    if not src.exists():
        print(f"❌ 找不到 {src}")
        return 2

    t0 = time.time()
    print(f"读取 {src.name}（{src.stat().st_size/1024/1024:.0f} MB）...")
    wb = load_workbook(src, read_only=True, data_only=True)
    ws = wb[a.sheet] if (a.sheet and a.sheet in wb.sheetnames) else wb.worksheets[a.sheet_index]
    print(f"工作表：{ws.title}（第 {wb.worksheets.index(ws)+1} 张，共 {len(wb.sheetnames)} 张）")

    if OUT.exists():
        OUT.unlink()
    con = sqlite3.connect(OUT)
    con.executescript(SCHEMA)

    batch, n = [], 0
    for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True)):
        if not row or not row[1]:
            continue
        rec = [norm(v) for v in row[: len(COLS)]]
        rec += [None] * (len(COLS) - len(rec))
        # 地区为空的行跳过（总览表里可能有）
        if not rec[7]:
            continue
        batch.append(tuple(rec[1:]))
        n += 1
        if len(batch) >= 5000:
            con.executemany(
                "INSERT OR REPLACE INTO field_meta VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
            con.commit()
            batch = []
            print(f"  {n:,} 行 ... {time.time()-t0:.0f}s", end="\r")
    if batch:
        con.executemany(
            "INSERT OR REPLACE INTO field_meta VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", batch)
    con.commit()

    total = con.execute("SELECT COUNT(*) FROM field_meta").fetchone()[0]
    regions = con.execute("SELECT COUNT(DISTINCT region) FROM field_meta").fetchone()[0]
    withdesc = con.execute(
        "SELECT COUNT(*) FROM field_meta WHERE description IS NOT NULL AND description<>''").fetchone()[0]
    con.close()
    wb.close()

    print(f"\n✅ 导入 {total:,} 行 / {regions} 个地区 / 有说明的 {withdesc:,} "
          f"（{time.time()-t0:.0f}s）-> {OUT.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
