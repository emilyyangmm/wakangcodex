# -*- coding: utf-8 -*-
"""按表达式把批次 case_tag 映射到 alpha，避免 alpha_ids.json 顺序错位。

用法
    python tools/map_results.py us442_a
    python tools/map_results.py us442_a --save

为什么需要它
------------
run_pool.py collect 写出的 alpha_ids.json 顺序与批次 cases 顺序并不总是一致
（有 case 未完成时会整体错位）。us442 就因此把 MP6eWLa9 误标成 sz_vect_2l。
本工具改为读每条 alpha 的真实 code，与批次里的 expr 做归一化比较后再匹配。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402


def norm(e: str) -> str:
    """去掉空白，便于比较。"""
    return re.sub(r"\s+", "", e or "")


def load_batch(tag: str) -> dict:
    p = ROOT / "20_batches" / f"{tag}.json"
    return json.loads(p.read_text(encoding="utf-8"))


def load_metrics(tag: str) -> dict:
    """results.json 或 results.jsonl，返回 {alpha: metrics}。"""
    d = ROOT / "30_runs" / tag
    out: dict[str, dict] = {}
    f1 = d / "results.json"
    if f1.exists():
        for r in json.loads(f1.read_text(encoding="utf-8")):
            if r.get("alpha"):
                out[r["alpha"]] = r
    f2 = d / "results.jsonl"
    if f2.exists():
        for line in f2.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("alpha"):
                    out.setdefault(r["alpha"], r)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--save", action="store_true", help="把映射写回 results.json 的 case_tag 字段")
    a = ap.parse_args(argv)

    batch = load_batch(a.tag)
    metrics = load_metrics(a.tag)
    if not metrics:
        print(f"{a.tag}: 没有结果文件")
        return 1

    by_expr = {norm(c["expr"]): c["tag"] for c in batch["cases"]}
    c = BrainClient()
    c.login()

    rows = []
    unmatched = []
    for aid, m in metrics.items():
        d = c.get_alpha_details(aid)
        code = (d.get("regular") or {}).get("code") or ""
        tag = by_expr.get(norm(code))
        if tag is None:
            unmatched.append((aid, code))
            tag = "?"
        rows.append(
            {
                "tag": tag,
                "alpha": aid,
                "sharpe": m.get("sharpe"),
                "fitness": m.get("fitness"),
                "turnover": m.get("turnover"),
                "margin": m.get("margin"),
                "code": code,
            }
        )

    rows.sort(key=lambda r: (-(r["sharpe"] or 0), r["tag"]))
    print("%-18s %-10s %-6s %-6s %-7s %-8s" % ("case", "alpha", "Sh", "Fit", "TVR%", "margin"))
    for r in rows:
        tvr = round(r["turnover"] * 100, 2) if r["turnover"] is not None else None
        mg = round(r["margin"] * 10000, 2) if r["margin"] is not None else None
        print("%-18s %-10s %-6s %-6s %-7s %-8s" % (r["tag"], r["alpha"], r["sharpe"], r["fitness"], tvr, mg))

    missing = [x["tag"] for x in batch["cases"] if x["tag"] not in {r["tag"] for r in rows}]
    if missing:
        print("\n未收到结果的 case：", ", ".join(missing))
    if unmatched:
        print("\n表达式未匹配上的 alpha（%d 条）：" % len(unmatched))
        for aid, code in unmatched:
            print("  %-10s %s" % (aid, code[:110]))

    if a.save:
        p = ROOT / "30_runs" / a.tag / "results.json"
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            mp = {r["alpha"]: r["tag"] for r in rows}
            for r in data:
                if r.get("alpha") in mp:
                    r["case_tag"] = mp[r["alpha"]]
            p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            print("\n已写回 case_tag →", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
