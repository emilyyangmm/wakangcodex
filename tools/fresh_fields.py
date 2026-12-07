# -*- coding: utf-8 -*-
"""找「新上架 + 少人用」的字段 —— 用 dateCreated 把金矿和死字段分开。

为什么要看创建日期（用户 2026-11-13 的判断）
    上架很久、userCount 仍为 0 的字段，大概率是**没信号**，不是金矿。
    真正值得试的是：**最近上架 + 还没人用 + 覆盖率高**。

平台字段接口返回的关键字段
    id / type / coverage / userCount / alphaCount / pyramidMultiplier / dateCreated

用法
    python tools/fresh_fields.py                          # 主题数据集
    python tools/fresh_fields.py --days 120 --max-users 3
    python tools/fresh_fields.py --datasets ai_equity_alpha,news_sentiment_dl
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"
CACHE = ROOT / "30_runs" / "_fresh_fields.json"

THEME_DATASETS = [
    "cre_exposure_model", "equity_forum_data", "news_sentiment_nlp", "event_relation",
    "news_sentiment_dl", "other546", "earnings_risk", "forward_beta_risk",
    "finnews_nlp_scores", "other250", "other545", "insider_feats", "board_network",
    "event_stock_model", "other623", "forum_sentiment", "price_signal_dl",
    "model140", "model313", "other635",
]


def fetch_dataset(c: BrainClient, ds: str, region: str, universe: str, delay: int,
                  max_pages: int = 30) -> list[dict]:
    out, off = [], 0
    for _ in range(max_pages):
        params = {"instrumentType": "EQUITY", "region": region, "delay": delay,
                  "universe": universe, "limit": 50, "offset": off, "dataset.id": ds}
        r = c.get(f"{API}/data-fields", params)
        if r.status_code != 200:
            break
        j = r.json()
        page = j.get("results", [])
        out += page
        off += 50
        if off >= j.get("count", 0) or not page:
            break
        time.sleep(0.05)
    return out


def fetch_global(c: BrainClient, region: str, universe: str, delay: int,
                 max_fields: int = 300) -> list[dict]:
    """按 dateCreated 倒序拉全平台最新字段。"""
    out, off = [], 0
    while len(out) < max_fields:
        params = {"instrumentType": "EQUITY", "region": region, "delay": delay,
                  "universe": universe, "limit": 50, "offset": off, "order": "-dateCreated"}
        r = c.get(f"{API}/data-fields", params)
        if r.status_code != 200:
            break
        page = r.json().get("results", [])
        if not page:
            break
        out += page
        off += 50
        time.sleep(0.05)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datasets", default="theme", help="theme | global | 逗号分隔的 dataset id")
    ap.add_argument("--region", default="USA")
    ap.add_argument("--universe", default="TOP3000")
    ap.add_argument("--delay", type=int, default=1)
    ap.add_argument("--days", type=int, default=180, help="只看最近 N 天上架的")
    ap.add_argument("--max-users", type=int, default=3)
    ap.add_argument("--min-cov", type=float, default=0.9)
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--max-fields", type=int, default=300, help="global 模式最多拉多少条")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args(argv)

    dss = THEME_DATASETS if a.datasets == "theme" else [x.strip() for x in a.datasets.split(",") if x.strip()]
    cutoff = date.today() - timedelta(days=a.days)

    cache = {}
    if CACHE.exists() and not a.refresh:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))

    c = BrainClient(); c.login()
    rows = []

    if a.datasets == "global":
        fs = fetch_global(c, a.region, a.universe, a.delay, a.max_fields)
        print(f"全平台最新字段：拉取 {len(fs)} 条")
        pools = [("__global__", fs)]
    else:
        pools = []
        for ds in dss:
            if ds in cache:
                fs = cache[ds]
            else:
                fs = fetch_dataset(c, ds, a.region, a.universe, a.delay)
                cache[ds] = fs
                print(f"  {ds}: {len(fs)} 个字段")
            pools.append((ds, fs))

    for ds, fs in pools:
        if not fs:
            continue
        for f in fs:
            dc = f.get("dateCreated")
            if not dc:
                continue
            try:
                dt = datetime.strptime(dc, "%Y-%m-%d").date()
            except Exception:
                continue
            if dt < cutoff:
                continue
            if (f.get("userCount") or 0) > a.max_users:
                continue
            if (f.get("coverage") or 0) < a.min_cov:
                continue
            rows.append({
                "dataset": (f.get("dataset") or {}).get("id") or ds,
                "field": f.get("id"), "type": f.get("type"),
                "cov": round(f.get("coverage") or 0, 3), "u": f.get("userCount") or 0,
                "a": f.get("alphaCount") or 0, "pm": f.get("pyramidMultiplier"),
                "created": dc,
            })

    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    rows.sort(key=lambda r: (r["created"], -r["cov"]), reverse=True)
    print(f"\n口径：最近 {a.days} 天 / u≤{a.max_users} / cov≥{a.min_cov} / {a.region} D{a.delay}")
    print(f"{'created':<12}{'dataset':<24}{'field':<46}{'type':<8}{'cov':>6}{'u':>4}{'pm':>6}")
    for r in rows[: a.top]:
        print(f"{r['created']:<12}{r['dataset']:<24}{r['field'][:44]:<46}"
              f"{str(r['type']):<8}{r['cov']:>6}{r['u']:>4}{(r['pm'] or 0):>6.2f}")
    print(f"\n合计 {len(rows)} 个候选")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
