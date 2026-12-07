# -*- coding: utf-8 -*-
"""把「某个日期起已提交的 alpha」拉成一张表，供面板「已提交」选项卡读。

为什么要这个
    提交过的 alpha 是唯一真实的成绩单：表达式、用了哪些字段、Sharpe/Fitness/换手/margin、
    命中什么类别。回测器的台账只有「模拟过」，没有「交过」。

产出
    30_runs/submitted_log.jsonl   一行一条（面板 /api/submitted 读它）
    30_runs/submitted_log.meta.json  {built, since, n, by_region}

用法
    .\\py.cmd tools\\submitted_log.py                      # 默认 2026-08-20 起
    .\\py.cmd tools\\submitted_log.py --since 2026-08-20
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "foundation"))

API = "https://api.worldquantbrain.com"
OUT = ROOT / "30_runs" / "submitted_log.jsonl"
META = ROOT / "30_runs" / "submitted_log.meta.json"
DB = ROOT / "foundation" / "fields.sqlite"

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# 分组/基础字段不算「用了的数据字段」
GROUPISH = {"industry", "subindustry", "sector", "market", "country", "exchange", "currency",
            "densify", "bucket", "cap", "close", "open", "high", "low", "volume", "returns",
            "vwap", "adv20", "assets", "true", "false",
            # SUPER alpha 的 selection 用 in(tags, "xxx")，tags 不是数据字段
            "tags"}


def ops_catalog() -> set[str]:
    p = ROOT / "foundation" / "operators.json"
    return {o["name"] for o in json.loads(p.read_text(encoding="utf-8"))}


def split_expr(expr: str, ops: set[str]) -> tuple[list[str], list[str]]:
    """返回 (算子列表, 字段列表)。字段 = 标识符 - 算子 - 赋值名 - 分组/基础量。"""
    body = re.sub(r"'[^']*'", "''", expr or "")
    body = re.sub(r'"[^"]*"', '""', body)  # SUPER 的 in(tags, "SA1021") 是双引号
    calls = set(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", body))
    assigns = set(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)", body))
    ids = set(IDENT.findall(body))
    used_ops = sorted(calls & ops)
    fields = sorted(ids - calls - assigns - ops - GROUPISH)
    return used_ops, fields


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2026-08-20")
    a = ap.parse_args(argv)
    since = a.since

    from brain_client import BrainClient  # noqa: PLC0415
    c = BrainClient()
    c.login()

    ops = ops_catalog()
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row

    def ds_of(field: str, region: str) -> str | None:
        r = con.execute("SELECT ds FROM fields WHERE region=? AND field=?", (region, field)).fetchone()
        if r:
            return r["ds"]
        r = con.execute("SELECT ds FROM fields WHERE field=? LIMIT 1", (field,)).fetchone()
        return r["ds"] if r else None

    rows, page = [], 0
    while page < 12:
        r = c.get(f"{API}/users/self/alphas",
                  params={"limit": 100, "offset": page * 100, "order": "-dateSubmitted",
                          "status": "ACTIVE"})
        if r.status_code != 200:
            print(f"  拉取 HTTP {r.status_code}：{r.text[:200]}")
            break
        got = r.json().get("results") or []
        if not got:
            break
        rows.extend(got)
        page += 1
        time.sleep(0.6)
    print(f"平台返回已提交（ACTIVE）{len(rows)} 条")

    out = []
    for x in rows:
        d = (x.get("dateSubmitted") or "")[:10]
        if not d or d < since:
            continue
        st = x.get("settings") or {}
        reg = st.get("region") or ""
        kind = (x.get("type") or "REGULAR").upper()
        code, sel, combo, n_comp = "", "", "", None
        if kind == "SUPER":
            # SUPER alpha 没有 regular.code：选谁靠 selection，怎么加权靠 combo
            sel = ((x.get("selection") or {}).get("code") or "")
            combo = ((x.get("combo") or {}).get("code") or "")
            code = f"[selection] {sel}\n[combo] {combo}"
            n_comp = (x.get("selection") or {}).get("operatorCount")
        elif isinstance(x.get("regular"), dict):
            code = x["regular"].get("code") or ""
        used_ops, fields = split_expr(code if kind != "SUPER" else sel + " " + combo, ops)
        dss = sorted({y for y in (ds_of(f, reg) for f in fields) if y})
        isd = x.get("is") or {}
        sh, fi = isd.get("sharpe"), isd.get("fitness")
        tv = isd.get("turnover")
        # U26 交付标准（总纲 §2）：Sharpe≥2 且 Fitness≥2 且换手 15~30%
        u26 = bool(sh is not None and fi is not None and tv is not None
                   and sh >= 2 and fi >= 2 and 0.15 <= tv <= 0.30)
        out.append({
            "alpha": x.get("id"),
            "type": kind,
            "submitted": d,
            "status": x.get("status"),
            "color": x.get("color"),
            "region": reg,
            "universe": st.get("universe"),
            "delay": st.get("delay"),
            "decay": st.get("decay"),
            "neut": st.get("neutralization"),
            "truncation": st.get("truncation"),
            "maxTrade": st.get("maxTrade"),
            "sharpe": sh,
            "fitness": fi,
            "turnover": tv,
            "margin_bp": round((isd.get("margin") or 0) * 10000, 2) if isd.get("margin") is not None else None,
            "returns": isd.get("returns"),
            "long": isd.get("longCount"),
            "short": isd.get("shortCount"),
            "expr": code,
            "selection": sel or None,
            "combo": combo or None,
            "ops": used_ops,
            "n_ops": len(used_ops),
            "fields": fields,
            "n_fields": len(fields),
            "datasets": dss,
            "atom": (len(dss) == 1) if (fields and kind != "SUPER") else None,
            "u26": u26,
        })

    out.sort(key=lambda r: r["submitted"], reverse=True)
    OUT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in out) + "\n", encoding="utf-8")
    META.write_text(json.dumps({
        "built": time.strftime("%Y-%m-%d %H:%M:%S"),
        "since": since,
        "n": len(out),
        "by_region": dict(Counter(r["region"] for r in out)),
        "by_month": dict(Counter(r["submitted"][:7] for r in out)),
        "by_type": dict(Counter(r["type"] for r in out)),
        "u26_pass": sum(1 for r in out if r["u26"]),
        "atom": sum(1 for r in out if r["atom"]),
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\n{since} 起已提交 {len(out)} 条 → {OUT.relative_to(ROOT)}")
    print(f"  U26 全达标（Sh≥2 & Fit≥2 & TVR15~30%）：{sum(1 for r in out if r['u26'])} 条")
    print(f"{'日期':<12}{'alpha':<10}{'类':<4}{'区':<6}{'Sh':>6}{'Fit':>6}{'TVR':>7}{'U26':>5} 数据集")
    for r in out:
        print(f"{r['submitted']:<12}{r['alpha']:<10}{r['type'][:3]:<4}{r['region']:<6}"
              f"{(r['sharpe'] or 0):>6.2f}{(r['fitness'] or 0):>6.2f}"
              f"{(r['turnover'] or 0)*100:>6.1f}%{'  ✓' if r['u26'] else '   '} "
              f"{','.join(r['datasets']) or '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
