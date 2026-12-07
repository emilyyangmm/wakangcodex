# -*- coding: utf-8 -*-
"""读 PROD_CORRELATION（PC）—— 不用等网页，直接问 API。

为什么需要
    `GET /alphas/{id}` 的 `is.checks` 里 PROD_CORRELATION 永远是 PENDING/None，
    以前只能让用户在提交页肉眼读，成本极高。
    实测发现真正给数据的是**直方图端点**：

        GET /alphas/{id}/correlations/prod
        → {"records": [[-1.0,-0.9,0], ... [0.7,0.8,19], ...],
           "max": 0.7779, "min": -0.637}

    第一次请求常返回 202 + Retry-After，必须按头轮询（本脚本已处理）。

判定口径（与提交页一致）
    PC = max
    PC <= 0.70                        → PASS
    PC > 0.70 且 Sharpe >= 1.1 × 对照 → PASS（10% 豁免）
    否则 FAIL

用法
    ./py.cmd tools/pc_read.py d5adErpx 78YJaOgL
    ./py.cmd tools/pc_read.py --tag us291_a        # 读某个批次全部 alpha
    ./py.cmd tools/pc_read.py --tag us291_a --csv 30_runs/us291_pc.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"
CUTOFF = 0.70
EXEMPT = 1.10


def read_pc(c: BrainClient, aid: str, tries: int = 15) -> float | None:
    """返回 max prod correlation；算不出来返回 None。

    注意两种「未就绪」：202+Retry-After，以及 **200 但 body 为空**（PC 还在算）。
    后者最容易踩 —— 以前当成失败直接返回 None，导致一批好 alpha 全判「未就绪」。
    """
    for i in range(tries):
        r = c._request("GET", f"{API}/alphas/{aid}/correlations/prod")
        ra = r.headers.get("Retry-After")
        if ra:
            # Retry-After 常是 1 秒，但 PC 实际要算十几分钟 —— 必须自己退避，否则白转 15 圈
            time.sleep(max(min(float(ra), 20.0), min(3.0 + i * 0.5, 12.0)))
            continue
        if r.status_code != 200:
            return None
        if not r.text.strip():
            time.sleep(5.0)
            continue
        try:
            return float(r.json().get("max"))
        except Exception:
            return None
    return None


def sharpe_of(c: BrainClient, aid: str) -> float | None:
    r = c.get(f"{API}/alphas/{aid}")
    if r.status_code != 200:
        return None
    return (r.json().get("is") or {}).get("sharpe")


def ids_from_tag(tag: str) -> list[str]:
    """从 30_runs/<tag>/results.json 或 _r_<tag>.jsonl 里取 alpha id。"""
    out: list[str] = []
    res = ROOT / "30_runs" / tag / "results.json"
    if res.exists():
        data = json.loads(res.read_text(encoding="utf-8"))
        for row in (data if isinstance(data, list) else data.get("results", [])):
            aid = row.get("alpha") or row.get("alpha_id") or row.get("id")
            if aid:
                out.append(aid)
        return out
    jl = ROOT / f"_r_{tag}.jsonl"
    if jl.exists():
        for line in jl.read_text(encoding="utf-8").splitlines():
            try:
                o = json.loads(line)
            except Exception:
                continue
            aid = o.get("alpha") or o.get("alpha_id") or o.get("id")
            if aid:
                out.append(aid)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--tag", help="按批次 tag 批量读")
    ap.add_argument("--csv", help="把结果写成 csv")
    ap.add_argument("--tries", type=int, default=15,
                    help="单条最多轮询次数；PC 要算十几分钟，等不到就调大（如 120）")
    a = ap.parse_args(argv)

    ids = list(a.ids)
    if a.tag:
        ids += ids_from_tag(a.tag)
    if not ids:
        sys.exit("没有 alpha id：给 id 或 --tag")

    c = BrainClient(); c.login()
    rows = []
    print(f"{'alpha':<10} {'sh':>6} {'PC':>7}  {'判定'}")
    for aid in dict.fromkeys(ids):
        sh = sharpe_of(c, aid)
        pc = read_pc(c, aid, tries=a.tries)
        if pc is None:
            verdict = "未就绪"
            pcs = "  --  "
        else:
            pcs = f"{pc:.4f}"
            if pc <= CUTOFF:
                verdict = "PASS"
            else:
                # 还有一条活路：Sharpe 比撞到的那条高 10% 以上。
                # 平台不告诉我们对标的是谁，所以这里只标「需 10% 豁免」。
                verdict = "FAIL(PC>0.70，需sh高10%)"
        print(f"{aid:<10} {('%.2f' % sh) if sh else '  --':>6} {pcs:>7}  {verdict}")
        rows.append({"alpha": aid, "sharpe": sh, "pc": pc, "verdict": verdict})

    if a.csv:
        p = ROOT / a.csv
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=["alpha", "sharpe", "pc", "verdict"])
            w.writeheader(); w.writerows(rows)
        print(f"→ {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
