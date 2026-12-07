# -*- coding: utf-8 -*-
"""跑 RA（Region-Agnostic）批次 —— 必须逐条发，不能数组。

为什么单独一个脚本
    普通批次用 `run_pool.py`（multi-sim 数组）。但 2026-09 七轮实测：
    **RA 用数组 POST 会整批 CANCELLED**，只能一条一条发。
    且一条 RA = 3~4 个地区各回测一遍，约 5 分钟，不能按普通 alpha 的速度估。

请求形态（从 LLKklbW6 / O0Wo5Jr7 反查确认）
    {"type": "REGION_AGNOSTIC",
     "settings": {region: "ALL", universe: "LARGE", delay: 1, ...},
     "regular": "<expr>"}
    → 平台按字段的地区覆盖自动生成 child（上限 4：USA/EUR/ASI/GLB）
    → 闸门 MIN_SUBMITTABLE_CHILDREN = 2

用法
    ./py.cmd tools/ra_run.py 20_batches/ra001_a.json
    ./py.cmd tools/ra_run.py 20_batches/ra001_a.json --dry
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

BASE = {
    "instrumentType": "EQUITY", "region": "ALL", "universe": "LARGE", "delay": 1,
    "decay": 8, "neutralization": "STATISTICAL", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}


def payload(case: dict, base: dict | None = None) -> dict:
    s = dict(base if base is not None else BASE)
    s.update(case.get("settings") or {})
    return {"type": "REGION_AGNOSTIC", "settings": s, "regular": case["expr"]}


def run_one(c: BrainClient, case: dict, wait: int, poll: int,
            base: dict | None = None) -> dict:
    # 429 CONCURRENT_SIMULATION_LIMIT_EXCEEDED：账号并发上限约 3，
    # 上一个被 kill 的跑批器会留下孤儿模拟占槽位。必须退避重试，不能直接放弃。
    r = None
    for attempt in range(12):
        r = c._request("POST", f"{API}/simulations", json=payload(case, base))
        if r.status_code != 429:
            break
        ra = r.headers.get("Retry-After")
        back = float(ra) if ra else min(30.0 * (attempt + 1), 120.0)
        print(f"   429 并发已满，等 {back:.0f}s 后重试（第 {attempt + 1} 次）", flush=True)
        time.sleep(back)
    if r is None or r.status_code >= 300:
        return {"tag": case["tag"],
                "error": f"HTTP {r.status_code if r is not None else '?'} {r.text[:160] if r is not None else ''}"}
    j = {}
    try:
        j = r.json() if r.text.strip() else {}
    except Exception:
        pass
    sim = j.get("id") or (r.headers.get("Location") or "").rsplit("/", 1)[-1]
    if not sim:
        return {"tag": case["tag"], "error": "没有拿到 simulation id"}

    t0 = time.time()
    while time.time() - t0 < wait:
        time.sleep(poll)
        k = c.get(f"{API}/simulations/{sim}")
        if k.status_code != 200:
            continue
        try:
            kj = k.json()
        except Exception:
            continue
        st = kj.get("status")
        if st in ("ERROR", "FAIL", "CANCELLED"):
            return {"tag": case["tag"], "sim": sim, "status": st,
                    "error": json.dumps(kj, ensure_ascii=False)[:300]}
        if st == "COMPLETE":
            # RA 的 simulation 响应里 **没有 children**，只有一个 "alpha"（= RA 父节点）。
            # 子节点要去 /alphas/{parent} 的 children 里拿。普通 REGULAR 才走 children。
            kids = [x.get("id") for x in (kj.get("children") or [])]
            return {"tag": case["tag"], "sim": sim, "status": st,
                    "alpha": kj.get("alpha"), "children": kids,
                    "secs": round(time.time() - t0)}
    return {"tag": case["tag"], "sim": sim, "error": f"等待超时 {wait}s"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--wait", type=int, default=900)
    ap.add_argument("--poll", type=int, default=20)
    ap.add_argument("--only", default="", help="只跑某些 tag，逗号分隔")
    a = ap.parse_args(argv)

    spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    cases = spec["cases"]
    # 顶层 settings 是批次基准（之前被忽略，导致所有 RA 都跑脚本内置的 decay 8/STATISTICAL）
    base = dict(BASE)
    base.update(spec.get("settings") or {})
    if a.only:
        want = {x.strip() for x in a.only.split(",")}
        cases = [x for x in cases if x["tag"] in want]

    out_dir = ROOT / "30_runs" / spec["tag"]
    out_dir.mkdir(parents=True, exist_ok=True)

    if a.dry:
        for cse in cases:
            print(json.dumps(payload(cse, base), ensure_ascii=False)[:400], "\n")
        print(f"(dry-run，{len(cases)} 条，base={ {k: base[k] for k in ('decay','truncation','neutralization','universe')} })")
        return 0

    c = BrainClient(); c.login()
    results = []
    for i, case in enumerate(cases, 1):
        print(f"[{i}/{len(cases)}] {case['tag']}  {case.get('note','')}", flush=True)
        r = run_one(c, case, a.wait, a.poll, base)
        results.append(r)
        if "error" in r:
            print("   ✗", r["error"], flush=True)
        else:
            print(f"   ✓ {r['secs']}s  children={r['children']}", flush=True)

    (out_dir / "ra_results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out_dir / 'ra_results.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
