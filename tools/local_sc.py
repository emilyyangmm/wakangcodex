# -*- coding: utf-8 -*-
"""本地计算 self-correlation（自相关），替代平台排队。

原理（来自社区帖 KZ79256）
    平台只拿你**已提交（OS 阶段）**的 alpha 做自相关比较。
    自相关 = 目标 alpha 的日收益序列 与 自己每个已提交 alpha 的日收益序列 的相关系数，
    取最大值。
    关键：PnL 端点是**累计值**，必须先做差分成日收益，再算相关。

本实现
    - 只用标准库（不依赖 pandas / numpy）
    - PnL 缓存到 30_runs/_pnl_cache.json，增量更新
    - 支持只看 PPAC 池（classifications 含 "Power Pool Alpha"）或排除 PPAC

用法
    python tools/local_sc.py --build                 # 建立/更新 PnL 缓存
    python tools/local_sc.py --check O0WbGZg7        # 算某条的自相关
    python tools/local_sc.py --check O0WbGZg7 --pool PPAC
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"
CACHE = ROOT / "30_runs" / "_pnl_cache.json"


def load_cache() -> dict:
    if CACHE.exists():
        try:
            return json.loads(CACHE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}
    return {}


def save_cache(d: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(d), encoding="utf-8")


def fetch_pnl(c: BrainClient, aid: str) -> dict[str, float] | None:
    r = c.get(f"{API}/alphas/{aid}/recordsets/pnl")
    if r.status_code != 200 or not r.text.strip():
        return None
    try:
        j = r.json()
    except Exception:  # noqa: BLE001
        return None
    return pnl_series(j)


def pnl_series(payload: dict) -> dict[str, float] | None:
    props = [p.get("name") for p in (payload.get("schema") or {}).get("properties", [])]
    if "date" not in props or "pnl" not in props:
        return None
    di, pi = props.index("date"), props.index("pnl")
    return {str(rec[di])[:10]: float(rec[pi]) for rec in (payload.get("records") or [])
            if rec and rec[pi] is not None}


def to_returns(series: dict[str, float], years: int = 4) -> dict[str, float]:
    """累计 PnL → 日收益（差分），并只保留最近 `years` 年。

    社区帖的关键细节：平台的自相关只取**最近 4 年**的收益序列；
    不截断会和线上读数差 0.03 左右。
    """
    dates = sorted(series)
    if dates:
        # 取最后一天往前推 years 年（按 365 天近似）
        cutoff = dates[max(0, len(dates) - years * 252)]
        dates = [d for d in dates if d >= cutoff]
    out, prev = {}, None
    for d in dates:
        v = series[d]
        if prev is not None:
            out[d] = v - prev
        prev = v
    return out


def corr(a: dict[str, float], b: dict[str, float]) -> float | None:
    keys = sorted(set(a) & set(b))
    if len(keys) < 60:
        return None
    xs = [a[k] for k in keys]
    ys = [b[k] for k in keys]
    n = len(keys)
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def list_submitted(c: BrainClient) -> list[dict]:
    """拿所有已提交（OS 阶段）alpha。"""
    out, off = [], 0
    while True:
        r = c.get(f"{API}/users/self/alphas",
                  params={"limit": 100, "offset": off, "stage": "OS",
                          "order": "-dateSubmitted"})
        if r.status_code != 200:
            # 退化：用 status=ACTIVE
            r = c.get(f"{API}/users/self/alphas",
                      params={"limit": 100, "offset": off, "status": "ACTIVE"})
            if r.status_code != 200:
                break
        page = r.json().get("results", [])
        if not page:
            break
        out += page
        off += 100
        if len(page) < 100:
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true", help="建立/更新 PnL 缓存")
    ap.add_argument("--check", default=None, help="要算自相关的 alpha id")
    ap.add_argument("--pool", default=None, choices=[None, "PPAC", "SelfCorr"],
                    help="PPAC=只比池里的；SelfCorr=排除池里的")
    ap.add_argument("--top", type=int, default=8)
    a = ap.parse_args()

    c = BrainClient(); c.login()
    cache = load_cache()

    if a.build or a.check:
        alphas = list_submitted(c)
        print(f"已提交 alpha：{len(alphas)} 条")
        meta = {}
        for x in alphas:
            aid = x.get("id")
            meta[aid] = {
                "region": (x.get("settings") or {}).get("region"),
                "is_ppac": any((cl or {}).get("name") == "Power Pool Alpha"
                               for cl in (x.get("classifications") or [])),
            }
            if aid not in cache:
                s = fetch_pnl(c, aid)
                if s:
                    cache[aid] = s
                    print(f"  + {aid} ({len(s)} 天)")
        save_cache(cache)
        print(f"缓存条目：{len(cache)}")

        if a.check:
            if a.check not in cache:
                s = fetch_pnl(c, a.check)
                if not s:
                    print(f"{a.check} 拿不到 PnL")
                    return 1
                cache[a.check] = s
                save_cache(cache)
            tgt = to_returns(cache[a.check])
            reg = meta.get(a.check, {}).get("region")
            # 🔴 只跟**已提交**的 alpha 比（meta 里有的才是已提交），
            #    否则会把同批未提交的候选算进去，得到 0.9+ 的假高相关
            submitted = set(meta)
            rows = []
            for aid, s in cache.items():
                if aid == a.check or aid not in submitted:
                    continue
                m = meta.get(aid, {})
                if reg and m.get("region") and m["region"] != reg:
                    continue
                if a.pool == "PPAC" and not m.get("is_ppac"):
                    continue
                if a.pool == "SelfCorr" and m.get("is_ppac"):
                    continue
                v = corr(tgt, to_returns(s))
                if v is not None:
                    rows.append((v, aid, m.get("is_ppac")))
            rows.sort(reverse=True)
            print(f"\n{a.check} 的本地自相关（region={reg}, pool={a.pool or '全部'}）")
            for v, aid, is_ppac in rows[:a.top]:
                print(f"  {v:+.4f}  {aid}{'  [PPAC]' if is_ppac else ''}")
            if rows:
                print(f"  ⇒ 最高 {rows[0][0]:+.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
