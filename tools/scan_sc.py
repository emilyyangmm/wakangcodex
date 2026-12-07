# -*- coding: utf-8 -*-
"""批量算本地自相关（SC），从颜色标记载荷里挑出「SC 干净」的候选。

为什么要批量
    local_sc.py 一次只算一条，每条都要重建已提交池、读缓存，几百条候选筛起来太慢。
    这个脚本复用 local_sc 的 corr/to_returns/fetch_pnl，只建一次池，逐条比对。

判据（用户 2026-11-28 明确的工作流）
    **SC 能本地算，所以先用 SC 筛；PC 只能提交时才知道，所以「SC 过、别的差一点」才值得修。**
    反过来「PC 已经很高」的条不要硬修（j2aPd3e5 的教训：CROWDING 中性化 PC 0.9422）。

用法
    python tools/scan_sc.py --min-sharpe 1.58 --min-fit 1.5
    python tools/scan_sc.py --colors PURPLE,GREEN,YELLOW --limit 120
    python tools/scan_sc.py --ids Jj8L5YMj,wpoVV2nY
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "lib"))

import local_sc as L  # noqa: E402
from brain_client import BrainClient  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan-file", default="_live_colored.json", help="颜色扫描结果")
    ap.add_argument("--colors", default="PURPLE,GREEN,YELLOW,BLUE")
    ap.add_argument("--ids", default=None, help="直接给 alpha id（逗号分隔），忽略颜色")
    ap.add_argument("--min-sharpe", type=float, default=1.58)
    ap.add_argument("--min-fit", type=float, default=1.5)
    ap.add_argument("--limit", type=int, default=80, help="最多检查多少条（按 fitness 降序）")
    ap.add_argument("--sc-line", type=float, default=0.70)
    ap.add_argument("--emit", default=None)
    a = ap.parse_args()

    c = BrainClient(); c.login()
    cache = L.load_cache()

    # 建已提交池（一次）
    submitted = L.list_submitted(c)
    meta = {}
    for x in submitted:
        aid = x.get("id")
        meta[aid] = {"region": (x.get("settings") or {}).get("region")}
    missing = [aid for aid in meta if aid not in cache]
    print(f"已提交池 {len(submitted)} 条，缓存缺 {len(missing)} 条")
    for i, aid in enumerate(missing[:60]):      # 一次最多补 60 条，不卡太久
        s = L.fetch_pnl(c, aid)
        if s:
            cache[aid] = s
    L.save_cache(cache)
    pool = {k: L.to_returns(v) for k, v in cache.items() if k in meta}
    print(f"池子可用 {len(pool)} 条\n")

    # 候选
    if a.ids:
        rows = json.load(open(a.scan_file, encoding="utf-8")) if Path(a.scan_file).exists() else []
        want = {x.strip() for x in a.ids.split(",") if x.strip()}
        cand = [x for x in rows if x.get("id") in want]
        # 不在扫描文件里的（比如注入的），补一个空壳
        have = {x["id"] for x in cand}
        for aid in want - have:
            cand.append({"id": aid, "color": "?", "status": "?", "is": {}})
    else:
        rows = json.load(open(a.scan_file, encoding="utf-8"))
        colors = {x.strip().upper() for x in a.colors.split(",") if x.strip()}
        cand = [x for x in rows
                if x.get("status") == "UNSUBMITTED" and x.get("color") in colors]
        def key(x):
            isx = x.get("is") or {}
            return (isx.get("fitness") or 0, isx.get("sharpe") or 0)
        cand.sort(key=key, reverse=True)
        cand = [x for x in cand
                if (x.get("is") or {}).get("sharpe") is not None
                and (x["is"].get("sharpe") or 0) >= a.min_sharpe
                and (x["is"].get("fitness") or 0) >= a.min_fit][: a.limit]

    print(f"候选 {len(cand)} 条，开始算 SC（阈值 {a.sc_line}）\n")
    print(f"{'alpha':11s} {'color':7s} {'Sh':>5} {'Fit':>5} {'tvr':>7} {'mg':>7} {'SC':>7}  判定")
    out = []
    for x in cand:
        aid = x["id"]
        isx = x.get("is") or {}
        if aid not in cache:
            s = L.fetch_pnl(c, aid)
            if not s:
                print(f"{aid:11s} {str(x.get('color')):7s} — PnL 拿不到")
                continue
            cache[aid] = s
        tgt = L.to_returns(cache[aid])
        best, who = 0.0, None
        for pid, pr in pool.items():
            if pid == aid:
                continue
            r = L.corr(tgt, pr)
            if r is not None and r > best:
                best, who = r, pid
        ok = best <= a.sc_line
        tvr = isx.get("turnover") or 0
        mg = (isx.get("margin") or 0) * 10000
        print(f"{aid:11s} {str(x.get('color')):7s} {isx.get('sharpe') or 0:5.2f} "
              f"{isx.get('fitness') or 0:5.2f} {tvr*100:6.1f}% {mg:6.1f}bp {best:7.4f}  "
              f"{'OK' if ok else 'HIGH'} {who or ''}")
        out.append({"id": aid, "color": x.get("color"), "sharpe": isx.get("sharpe"),
                    "fitness": isx.get("fitness"), "turnover": tvr, "margin_bp": mg,
                    "sc": round(best, 4), "sc_ok": ok, "sc_top": who})
    L.save_cache(cache)
    clean = [x for x in out if x["sc_ok"]]
    print(f"\n=== SC 干净（≤{a.sc_line}）: {len(clean)} / {len(out)} ===")
    for x in sorted(clean, key=lambda y: -(y["fitness"] or 0)):
        print(f"  {x['id']:11s} {x['color']:7s} Sh{x['sharpe']:5.2f} Fit{x['fitness']:5.2f} "
              f"tvr{x['turnover']*100:5.1f}% SC{x['sc']:.4f}")
    if a.emit:
        Path(a.emit).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写出 {a.emit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
