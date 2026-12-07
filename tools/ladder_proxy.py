# -*- coding: utf-8 -*-
"""IS_LADDER_SHARPE 本地代理：拉 alpha 日 PnL，算近 N 年 Sharpe。

为什么要这个：实测三条 alpha 的平台 ladder 读数与「近 2 年 Sharpe」偏移
稳定在 +0.04~0.05，说明 ladder 基本就是近两年 Sharpe 的换算。有了本地代理，
调参时不必再打 /check（/check 有频率限制），模拟完直接算即可。

用法
    python tools/ladder_proxy.py 9qGP7PLd KPVY95z8 d598xMRj
    python tools/ladder_proxy.py --batch usa_insider_combo3 --years 2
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
BOOK = 20_000_000.0
LADDER_MIN = 1.58


def fetch_pnl(c, aid, col=1):
    url = f"{API}/alphas/{aid}/recordsets/pnl"
    for _ in range(8):
        r = c._request("GET", url)
        if r.status_code == 200 and r.text.strip():
            rows = r.json().get("records") or []
            return [(x[0], float(x[col])) for x in rows]
        ra = r.headers.get("Retry-After")
        time.sleep(min(float(ra), 10) if ra else 3)
    return []


def sharpe(series):
    n = len(series)
    if n < 30:
        return None
    m = sum(series) / n
    v = sum((x - m) ** 2 for x in series) / (n - 1)
    sd = v ** 0.5
    return None if sd == 0 else m / sd * (252 ** 0.5)


def window_sharpe(dates, cum, years, col_off=0):
    """近 years 年的年化 Sharpe（累计 PnL 先差分）。"""
    if not dates:
        return None
    cut = str(int(dates[-1][:4]) - years + 1)
    idx = [i for i, d in enumerate(dates) if d[:4] >= cut]
    if len(idx) < 60:
        return None
    i0 = max(idx[0] - 1, 0)
    rets = [(cum[i] - cum[i - 1]) / BOOK for i in idx if i > i0]
    return sharpe(rets)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("aids", nargs="*")
    ap.add_argument("--batch", help="从 30_runs/<batch>/ids.json 读 tag->alpha")
    ap.add_argument("--years", type=int, default=2)
    ap.add_argument("--rn", action="store_true", help="用 risk-neutralized PnL")
    ap.add_argument("--yearly", action="store_true", help="同时打印逐年 Sharpe")
    a = ap.parse_args(argv)

    items = []
    if a.batch:
        p = ROOT / "30_runs" / a.batch / "ids.json"
        m = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(m, list):
            for row in m:
                if row.get("alpha_id"):
                    items.append((row.get("tag", ""), row["alpha_id"]))
        elif isinstance(m, dict):
            for tag, v in m.items():
                items.append((tag, v if isinstance(v, str) else v.get("alpha_id")))
    items += [("", x) for x in a.aids]

    c = BrainClient()
    c.login()
    print(f"{'tag':18s} {'alpha':10s} {'sh_all':>7s} {'sh_2y':>7s} "
          f"{'sh_1y':>7s} {'proxy':>7s}  verdict")
    for tag, aid in items:
        if not aid:
            continue
        col = 2 if a.rn else 1
        rows = fetch_pnl(c, aid, col)
        if not rows:
            print(f"{tag:18s} {aid:10s}  无 PnL")
            continue
        dates = [d for d, _ in rows]
        cum = [v for _, v in rows]
        s_all = window_sharpe(dates, cum, 10)
        s2 = window_sharpe(dates, cum, a.years)
        s1 = window_sharpe(dates, cum, 1)
        proxy = (s2 + 0.04) if s2 else None
        ok = "✅" if (s_all or 0) >= LADDER_MIN and (proxy or 0) >= LADDER_MIN else "❌"
        print(f"{tag:18s} {aid:10s} {s_all:7.3f} {s2:7.3f} {s1:7.3f} "
              f"{proxy:7.3f}  {ok}")
        if a.yearly:
            by_year = {}
            for i in range(1, len(cum)):
                by_year.setdefault(dates[i][:4], []).append((cum[i] - cum[i - 1]) / BOOK)
            print("      " + "  ".join(
                f"{y}={sharpe(v):.2f}" for y, v in sorted(by_year.items()) if sharpe(v)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
