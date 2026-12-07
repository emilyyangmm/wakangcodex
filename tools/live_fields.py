# -*- coding: utf-8 -*-
"""实时拉取指定数据集的字段清单（/data-fields），落 30_runs/_live_<ds>.json。

为什么必须做这一步：foundation/fields.sqlite 里 option_horizon_decomp 的字段名
在平台上不存在（us361 首批 4 条全部 `unknown variable`）。
字段库只能当"候选线索"，真正生成表达式前必须用线上清单核验一次。

用法：
    python tools/live_fields.py option_horizon_decomp pattern_scores --region USA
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


def fetch(c, ds, region, universe, delay, max_pages=40):
    out, off = [], 0
    for _ in range(max_pages):
        params = {"instrumentType": "EQUITY", "region": region, "delay": delay,
                  "universe": universe, "limit": 50, "offset": off,
                  "dataset.id": ds}
        r = c.get(f"{API}/data-fields", params)
        if r.status_code != 200:
            print(f"  {ds}: HTTP {r.status_code} {(r.text or '')[:120]}")
            break
        j = r.json()
        page = j.get("results", [])
        out += page
        off += 50
        if off >= j.get("count", 0) or not page:
            break
        time.sleep(0.05)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("datasets", nargs="+")
    ap.add_argument("--region", default="USA")
    ap.add_argument("--universe", default="TOP3000")
    ap.add_argument("--delay", type=int, default=1)
    a = ap.parse_args(argv)

    c = BrainClient()
    c.login()
    outdir = ROOT / "30_runs"
    outdir.mkdir(exist_ok=True)

    for ds in a.datasets:
        rows = fetch(c, ds, a.region, a.universe, a.delay)
        slim = []
        for r in rows:
            cov = (r.get("coverage") or 0) * 100
            ac = (r.get("alphaCount") or 0)
            uc = (r.get("userCount") or 0)
            slim.append({"id": r.get("id"), "type": r.get("type"),
                         "cov": round(cov, 2), "ac": ac, "uc": uc,
                         "desc": (r.get("description") or "")[:120]})
        p = outdir / f"_live_{ds}.json"
        p.write_text(json.dumps(slim, ensure_ascii=False, indent=1), encoding="utf-8")
        free = [s for s in slim if s["ac"] == 0 and s["cov"] >= 90]
        print(f"{ds}: {len(slim)} 字段，其中 ac=0 且 cov>=90% 的 {len(free)} 个 → {p.name}")
        for s in free[:8]:
            print(f"    {s['id']}  cov={s['cov']}%  ac={s['ac']}  uc={s['uc']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
