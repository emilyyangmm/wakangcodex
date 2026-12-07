# -*- coding: utf-8 -*-
"""探端点：GET 一个或多个路径，打印状态码与响应开头。

用途
    平台没有文档，很多端点只能试。这个脚本让"试"变成一条命令，
    不用每次改代码。

用法
    python tools/get.py /agreements /users/self/consultant/summary
    python tools/get.py /agreements --full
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--full", action="store_true", help="打印完整响应")
    ap.add_argument("--chars", type=int, default=600)
    a = ap.parse_args(argv)

    c = BrainClient(); c.login()
    for p in a.paths:
        url = p if p.startswith("http") else API + ("/" + p.lstrip("/"))
        try:
            r = c.get(url)
        except Exception as e:
            print(f"{p}  请求失败 {type(e).__name__}: {e}")
            continue
        body = r.text.strip()
        print(f"\n=== {p}  HTTP {r.status_code}  len={len(body)} ===")
        if not body:
            print("  (空响应 —— 长轮询端点通常表示仍在计算)")
            continue
        try:
            obj = r.json()
            txt = json.dumps(obj, ensure_ascii=False, indent=2)
        except Exception:
            txt = body
        print(txt if a.full else txt[: a.chars])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
