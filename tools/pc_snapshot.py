# -*- coding: utf-8 -*-
"""把每条 alpha 的生产相关性（PC）与自相关（SC）留档，供面板「已提交」页显示。

为什么需要
    平台 UI 在 alpha 提交后就不再显示 PC/SC 明细，但接口本身还在返回数据
    （2026-11-28 实测：已提交的 blad9WlM 仍能拉到 PC max=0.7643）。
    所以「提交前抓一次、落到本地」是唯一可靠办法 —— 面板读本地文件，不依赖平台 UI。

口径（2026-11-28 实测确认）
    GET /alphas/{id}/correlations/prod  → 顶层 max 就是平台的 Prod Correlation
        RR5qA91b 平台报 0.5974，接口 max=0.5974，逐位一致。
    GET /alphas/{id}/correlations/self  → 顶层 max 就是平台的 Self Correlation
        没有撞车时接口无 body / max 为 null，对应平台显示 "Self-correlation is none"。

产出
    30_runs/submitted_pc.json   {alpha: {"pc": 0.5974, "sc": null, "ts": "...", "region": "ASI"}}

用法
    .\\py.cmd tools\\pc_snapshot.py --alpha RR5qA91b
    .\\py.cmd tools\\pc_snapshot.py --from-log            # 回填 submitted_log.jsonl 全部
    .\\py.cmd tools\\pc_snapshot.py --from-log --force    # 全部重抓
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"
RUNS = ROOT / "30_runs"
OUT = RUNS / "submitted_pc.json"
LOG = RUNS / "submitted_log.jsonl"
BJ = timezone(timedelta(hours=8))


def load() -> dict:
    if OUT.exists():
        try:
            return json.loads(OUT.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}
    return {}


def save(d: dict) -> None:
    OUT.write_text(json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def poll_max(c: BrainClient, aid: str, kind: str, tries: int = 12) -> float | None:
    """轮询取顶层 max。无撞车/无数据时返回 None。"""
    url = f"{API}/alphas/{aid}/correlations/{kind}"
    for _ in range(tries):
        try:
            r = c._request("GET", url)
        except Exception:  # noqa: BLE001
            time.sleep(3)
            continue
        if r.status_code == 200 and (r.text or "").strip():
            try:
                j = r.json()
            except Exception:  # noqa: BLE001
                return None
            v = j.get("max")
            if v is not None:
                return round(float(v), 4)
            recs = j.get("records") or []
            if not recs:
                return None
            vals = [x[5] for x in recs if isinstance(x, list) and len(x) > 5 and x[5] is not None]
            return round(max(vals), 4) if vals else None
        ra = r.headers.get("Retry-After")
        time.sleep(min(float(ra), 8) if ra else 4)
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--alpha", action="append", default=[], help="指定 alpha id，可重复")
    ap.add_argument("--from-log", action="store_true", help="回填 submitted_log.jsonl 里全部已提交 alpha")
    ap.add_argument("--force", action="store_true", help="已有记录也重抓")
    ap.add_argument("--sleep", type=float, default=0.6, help="每条之间停顿秒数")
    a = ap.parse_args(argv)

    ids = list(a.alpha)
    region = {}
    if a.from_log:
        if not LOG.exists():
            print("找不到 submitted_log.jsonl，先跑 tools/submitted_log.py")
            return 1
        for line in LOG.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("alpha"):
                ids.append(r["alpha"])
                region[r["alpha"]] = r.get("region")
    ids = list(dict.fromkeys(ids))
    if not ids:
        print("没有要抓的 alpha（用 --alpha 或 --from-log）")
        return 1

    d = load()
    c = BrainClient()
    c.login()

    todo = [x for x in ids if a.force or x not in d or d[x].get("pc") is None]
    print(f"共 {len(ids)} 条，需要抓 {len(todo)} 条（已有 {len(ids) - len(todo)} 条）")
    for i, aid in enumerate(todo, 1):
        pc = poll_max(c, aid, "prod")
        sc = poll_max(c, aid, "self")
        d[aid] = {
            "pc": pc, "sc": sc,
            "ts": datetime.now(BJ).strftime("%Y-%m-%d %H:%M"),
            **({"region": region[aid]} if region.get(aid) else {}),
        }
        print(f"  [{i}/{len(todo)}] {aid:10s} PC={pc}  SC={sc}", flush=True)
        save(d)   # 每条都落盘：面板要能实时看到，不能等批量
        time.sleep(a.sleep)

    save(d)
    print(f"已写入 {OUT}（{len(d)} 条）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
