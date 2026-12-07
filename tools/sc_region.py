# -*- coding: utf-8 -*-
"""按区算自相关：候选 vs 该区已提交的 alpha。

为什么需要
    `tools/local_sc.py` 用「候选自己在 meta 里的 region」来过滤，
    但候选（尤其 RA 子节点）通常是 UNSUBMITTED，meta 里没有它 ⇒ reg=None ⇒
    会拿**所有区**的已提交 alpha 去比，得到虚高的相关性。

    实测教训：RA 子节点 `npa20xpz`(USA) 被算成 0.8920（撞 `rK5ePajo`，USA，对）；
    但如果拿 GLB 子节点去和 USA 池比，结论就是错的。

用法
    ./py.cmd -u tools/sc_region.py npa20xpz:USA A1xP6j1E:GLB vRAl0wRr:EUR
"""
from __future__ import annotations

import argparse
import json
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


def save_cache(c: dict) -> None:
    CACHE.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")


def fetch_pnl(sess, aid: str) -> dict | None:
    import time
    for k in range(8):
        r = sess.get(f"{API}/alphas/{aid}/recordsets/pnl")
        if r.status_code == 200 and r.text.strip():
            js = r.json()
            names = [p.get("name") for p in (js.get("schema") or {}).get("properties") or []]
            if "date" not in names or "pnl" not in names:
                return None
            di, pi = names.index("date"), names.index("pnl")
            return {row[di]: row[pi] for row in (js.get("records") or []) if row[di]}
        time.sleep(8)
    return None


def to_returns(series: dict) -> dict:
    days = sorted(series)
    out = {}
    for i in range(1, len(days)):
        out[days[i]] = series[days[i]] - series[days[i - 1]]
    return out


def corr(a: dict, b: dict) -> tuple[float, int]:
    common = sorted(set(a) & set(b))
    if len(common) < 200:
        return float("nan"), len(common)
    xa = [a[d] for d in common]
    xb = [b[d] for d in common]
    n = len(xa)
    ma, mb = sum(xa) / n, sum(xb) / n
    va = sum((v - ma) ** 2 for v in xa) ** 0.5
    vb = sum((v - mb) ** 2 for v in xb) ** 0.5
    if va == 0 or vb == 0:
        return float("nan"), n
    return sum((xa[i] - ma) * (xb[i] - mb) for i in range(n)) / (va * vb), n


def list_submitted(sess) -> list[dict]:
    out, off = [], 0
    while True:
        r = sess.get(f"{API}/users/self/alphas",
                     params={"limit": 100, "offset": off, "status": "ACTIVE"})
        if r.status_code != 200:
            break
        js = r.json()
        out += js.get("results") or []
        off += 100
        if off >= (js.get("count") or 0):
            break
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pairs", nargs="+", help="alpha:REGION")
    ap.add_argument("--top", type=int, default=6)
    a = ap.parse_args()

    c = BrainClient()
    c.login()
    cache = load_cache()

    subs = list_submitted(c)
    meta = {}
    for x in subs:
        meta[x.get("id")] = (x.get("settings") or {}).get("region")
    print(f"已提交（ACTIVE）{len(subs)} 条；"
          f"其中 USA {sum(1 for v in meta.values() if v == 'USA')} / "
          f"EUR {sum(1 for v in meta.values() if v == 'EUR')} / "
          f"ASI {sum(1 for v in meta.values() if v == 'ASI')} / "
          f"GLB {sum(1 for v in meta.values() if v == 'GLB')}")

    for pair in a.pairs:
        aid, _, reg = pair.partition(":")
        reg = reg or "USA"
        if aid not in cache:
            s = fetch_pnl(c.s, aid)
            if not s:
                print(f"\n{aid} 拿不到 PnL")
                continue
            cache[aid] = s
            save_cache(cache)
        tgt = to_returns(cache[aid])
        rows = []
        for oid, oser in cache.items():
            if oid == aid or oid not in meta:
                continue
            if meta[oid] != reg:
                continue
            v, n = corr(tgt, to_returns(oser))
            if v == v:
                rows.append((v, oid, n))
        rows.sort(reverse=True)
        print(f"\n{aid} ({reg}) 同区已提交 {len(rows)} 条可比")
        for v, oid, n in rows[: a.top]:
            print(f"  {v:+.4f}  {oid}  ({n} 天)")
        mx = rows[0][0] if rows else float("nan")
        print(f"  ⇒ 最高 {mx:+.4f}  {'PASS' if mx == mx and mx <= 0.70 else 'FAIL'}")


if __name__ == "__main__":
    main()
