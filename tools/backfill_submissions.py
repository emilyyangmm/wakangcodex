# -*- coding: utf-8 -*-
"""回填 submissions.jsonl 里缺失的 expr / leg_signature（撞车检查的前提）。

为什么必须做
    leg_guard 的撞车检查靠 leg_signature；如果已提交记录里没有表达式，
    检查就是空转 —— 看起来"全部 OK"，实际一条都没比。

用法
    python tools/backfill_submissions.py
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402


def main() -> int:
    p = ROOT / "30_runs" / "submissions.jsonl"
    if not p.exists():
        print("没有 submissions.jsonl")
        return 1
    rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    con = sqlite3.connect(ROOT / "foundation" / "fields.sqlite")
    c = BrainClient(); c.login()

    filled = 0
    for r in rows:
        if r.get("expr"):
            continue
        aid = r.get("aid")
        if not aid:
            continue
        try:
            d = c.get_alpha_details(aid)
        except Exception as e:
            print(f"  跳过 {aid}: {type(e).__name__}")
            continue
        code = (d.get("regular") or {}).get("code") or ""
        if not code:
            print(f"  跳过 {aid}: 没有 regular.code")
            continue
        region = r.get("region") or (d.get("settings") or {}).get("region") or "USA"
        flds = set()
        for ident in set(re.findall(r"[a-z_][a-z0-9_]*", code)):
            if con.execute("SELECT 1 FROM fields WHERE region=? AND field=?",
                           (region, ident)).fetchone():
                flds.add(ident)
        r["expr"] = code
        r["leg_signature"] = sorted(flds)
        r.setdefault("backfilled", True)
        filled += 1
        print(f"  ✓ {aid}: {len(flds)} 个字段")

    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                 encoding="utf-8")
    print(f"\n回填 {filled} 条；现在带 expr 的共 {sum(1 for r in rows if r.get('expr'))}/{len(rows)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
