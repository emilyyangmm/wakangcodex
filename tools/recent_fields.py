# -*- coding: utf-8 -*-
"""recent_fields —— 按官方 TIPS 口径筛「新上线 + 没人用过」的字段。

官方原话（2026-11-12 BRAIN TIPS · DATA）：
  01 多用今年新上线的数据 —— 质量好（清洗修正过）、用的人少。
     怎么找：Data Explorer 数据集列表看「Last field added」，字段列表看「Date added」。
  02 用之前先了解数据本身 —— 更新频率 / 取值范围 / 覆盖率。
  03 在同一个数据集内组合字段 —— 保住 ATOM。

API 已提供 `dateCreated`（= Date added）与 `dateCoverage`（= Date Coverage），
而 `foundation/fields.sqlite` **这两列都没有**（它来自静态索引）。
本工具直接走 live API，按 `order=-dateCreated` 倒序翻页，翻到早于 `--since` 就停。

用法：
    python tools/recent_fields.py --region USA --since 2026-01-01
    python tools/recent_fields.py --region USA --since 2026-01-01 --ds analyst4
    python tools/recent_fields.py --region USA --since 2026-01-01 --max-users 0 --min-cov 0.5
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "foundation"))

from brain_client import BrainClient, BRAIN  # noqa: E402

HDR = {"Accept": "application/json;version=2.0"}
PAGE = 50


def get(c, params, tries=4):
    r = None
    for _ in range(tries):
        r = c._request("GET", f"{BRAIN}/data-fields", params=params, headers=HDR)
        if "Retry-After" in r.headers:
            time.sleep(min(float(r.headers["Retry-After"]), 20))
            continue
        if r.status_code == 401:
            c.login()
            continue
        return r
    return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="USA")
    ap.add_argument("--universe", default="TOP3000")
    ap.add_argument("--delay", type=int, default=1)
    ap.add_argument("--since", default="2026-01-01", help="只看这个日期之后上线的字段")
    ap.add_argument("--ds", default=None, help="只查某个数据集")
    ap.add_argument("--max-users", type=int, default=None)
    ap.add_argument("--min-cov", type=float, default=None, help="Instrument Coverage 下限")
    ap.add_argument("--min-date-cov", type=float, default=None, help="Date Coverage 下限")
    ap.add_argument("--type", default=None, help="MATRIX / VECTOR")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    c = BrainClient()
    c.login()

    rows, off, stop = [], 0, False
    while not stop and off < 6000:
        p = {"region": a.region, "universe": a.universe, "delay": a.delay,
             "instrumentType": "EQUITY", "order": "-dateCreated",
             "limit": PAGE, "offset": off}
        if a.ds:
            p["dataset.id"] = a.ds
        r = get(c, p)
        if r.status_code != 200:
            print("HTTP", r.status_code, (r.text or "")[:200])
            break
        res = r.json().get("results") or []
        if not res:
            break
        for f in res:
            dc = (f.get("dateCreated") or "")[:10]
            if dc and dc < a.since:
                stop = True          # 已倒序，后面的都更老
                break
            rows.append(f)
        off += PAGE
        time.sleep(0.12)
        if off % 500 == 0:
            print(f"  ... 已扫 {off} 条，命中 {len(rows)}", flush=True)

    # 过滤
    def keep(f):
        if a.max_users is not None and (f.get("userCount") or 0) > a.max_users:
            return False
        if a.min_cov is not None and float(f.get("coverage") or 0) < a.min_cov:
            return False
        if a.min_date_cov is not None and float(f.get("dateCoverage") or 0) < a.min_date_cov:
            return False
        if a.type and (f.get("type") or "").upper() != a.type.upper():
            return False
        return True

    sel = [f for f in rows if keep(f)]
    sel.sort(key=lambda f: ((f.get("userCount") or 0), -(f.get("coverage") or 0)))

    print(f"\n{ a.region }/{a.universe}  上线于 {a.since} 之后的字段 {len(rows)} 个，"
          f"过滤后 {len(sel)} 个")
    print("%-10s %-46s %-7s %6s %6s %6s %5s %5s  %s" % (
        "上线", "field", "type", "cov", "dcov", "pm", "u", "a", "dataset"))
    for f in sel[: a.limit]:
        print("%-10s %-46s %-7s %6.3f %6.3f %6.2f %5s %5s  %s" % (
            (f.get("dateCreated") or "")[:10], (f.get("id") or "")[:46], f.get("type"),
            float(f.get("coverage") or 0), float(f.get("dateCoverage") or 0),
            float(f.get("pyramidMultiplier") or 0),
            f.get("userCount"), f.get("alphaCount"),
            (f.get("dataset") or {}).get("id")))

    if a.out:
        slim = [{k: f.get(k) for k in ("id", "type", "coverage", "dateCoverage",
                                       "dateCreated", "userCount", "alphaCount",
                                       "pyramidMultiplier", "description")}
                | {"dataset": (f.get("dataset") or {}).get("id"),
                   "category": (f.get("category") or {}).get("id")}
                for f in sel]
        Path(a.out).write_text(json.dumps(slim, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n已写出 {a.out}（{len(slim)} 条）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
