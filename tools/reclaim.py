# -*- coding: utf-8 -*-
"""回收某个批次已跑完、但还没 collect 的结果，按 chunk 顺序把 alpha 对回原 case。

为什么不直接用 run_pool collect
    collect 只按 pending 顺序拉 alpha_ids，chunk 部分失败会错位；
    且它把结果按 sharpe 排序，丢掉「哪条表达式对应哪条 alpha」。
    这里按 _events.jsonl 的 (chunk, sim) + cases[chunk*size + k] 严格对齐，
    并把 turnover / MATCHES_THEMES 一起取回来，直接能判主题。

限速（2026-11-20 实测教训）
    GET /alphas/{id} 密集请求会触发 Retry-After 两千多秒的惩罚。
    本工具串行 + 默认 0.6s 间隔 + 429 读 Retry-After 退避，checkpoint 断点续传。

用法
    python tools/reclaim.py us377_a us378_a us379_a --chunk 3
    python tools/reclaim.py vec01 --chunk 4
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
EVENTS = ROOT / "30_runs" / "_events.jsonl"


def events_for(tag: str) -> list[dict]:
    out = []
    if not EVENTS.exists():
        return out
    for ln in EVENTS.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        try:
            e = json.loads(ln)
        except Exception:  # noqa: BLE001
            continue
        if e.get("tag") == tag and e.get("kind") == "ok" and e.get("sim"):
            out.append(e)
    dedup: dict[int, dict] = {}
    for e in out:
        dedup[int(e["chunk"])] = e
    return [dedup[k] for k in sorted(dedup)]


def chunk_size_of(tag: str, default: int) -> int:
    p = ROOT / "30_runs" / tag / "pending.jsonl"
    if p.exists():
        for ln in p.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                try:
                    return len(json.loads(ln).get("tags") or []) or default
                except Exception:  # noqa: BLE001
                    break
    return default


def get_json(c: BrainClient, url: str, gap: float) -> dict | None:
    for attempt in range(6):
        r = c._request("GET", url)
        if r.status_code == 200:
            time.sleep(gap)
            try:
                return r.json()
            except Exception:  # noqa: BLE001
                return None
        if r.status_code == 429:
            ra = r.headers.get("Retry-After")
            wait = float(ra) if ra else 30.0
            print(f"    429，退避 {min(wait, 120):.0f}s")
            time.sleep(min(wait, 120))
            continue
        time.sleep(3 + attempt * 2)
    return None


def reclaim(c: BrainClient, tag: str, default_chunk: int, gap: float) -> list[dict]:
    bp = ROOT / "20_batches" / f"{tag}.json"
    if not bp.exists():
        print(f"{tag}: 缺批次文件")
        return []
    spec = json.loads(bp.read_text(encoding="utf-8"))
    cases = spec.get("cases", [])
    base = spec.get("settings") or {}
    evs = events_for(tag)
    if not evs:
        print(f"{tag}: 没有事件记录")
        return []
    chunk = chunk_size_of(tag, default_chunk)

    out_dir = ROOT / "30_runs" / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    ck_path = out_dir / "harvest_ck.json"
    done: dict[str, dict] = {}
    if ck_path.exists():
        try:
            done = json.loads(ck_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            done = {}

    rows = []
    for e in evs:
        ci = int(e["chunk"])
        j = get_json(c, f"{API}/simulations/{e['sim']}", gap)
        if not j:
            print(f"  {tag} chunk {ci}: sim 读不到")
            continue
        kids = j.get("children") or []
        if not kids:
            kids = [None] if j.get("alpha") else []
        for k, kid in enumerate(kids):
            idx = ci * chunk + k
            if idx >= len(cases):
                continue
            aid = j.get("alpha") if kid is None else None
            if kid is not None:
                kj = get_json(c, f"{API}/simulations/{kid}", gap)
                if not kj:
                    continue
                aid = kj.get("alpha")
            if not aid:
                continue
            case = cases[idx]
            st = dict(base)
            st.update(case.get("settings") or {})
            rec = done.get(aid)
            if rec is None:
                d = get_json(c, f"{API}/alphas/{aid}", gap)
                if not d:
                    continue
                isd = d.get("is") or {}
                chk = {x.get("name"): x for x in (isd.get("checks") or [])}
                th = chk.get("MATCHES_THEMES") or {}
                # 主题名在 themes 数组里，不在 value（value 恒为 None）
                tlist = th.get("themes") or []
                rec = {
                    "alpha": aid,
                    "sharpe": isd.get("sharpe"),
                    "fitness": isd.get("fitness"),
                    "turnover": isd.get("turnover"),
                    "margin": isd.get("margin"),
                    "sub": (chk.get("LOW_SUB_UNIVERSE_SHARPE") or {}).get("value"),
                    "themes": [t.get("name") for t in tlist if t.get("name")],
                    "theme_mult": th.get("multiplier"),
                    "themes_result": th.get("result"),
                    "region": st.get("region"), "universe": st.get("universe"),
                    "delay": st.get("delay"), "decay": st.get("decay"),
                    "neutralization": st.get("neutralization"),
                }
                done[aid] = rec
                ck_path.write_text(json.dumps(done, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
            rows.append({**rec, "chunk": ci, "case_tag": case.get("tag"),
                         "expr": case.get("expr", ""), "note": case.get("note", "")})

    rows.sort(key=lambda x: -(x.get("sharpe") or -9))
    (out_dir / "results.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    print(f"{tag}: {len(rows)} 条 → {out_dir / 'results.jsonl'}（chunk={chunk}）")
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tags", nargs="+")
    ap.add_argument("--chunk", type=int, default=3)
    ap.add_argument("--gap", type=float, default=0.6)
    a = ap.parse_args(argv)
    c = BrainClient()
    c.login()
    total = 0
    for t in a.tags:
        total += len(reclaim(c, t, a.chunk, a.gap))
    print(f"合计收齐 {total} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
