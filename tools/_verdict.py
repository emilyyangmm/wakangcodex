# -*- coding: utf-8 -*-
"""对指定 alpha 用本项目 channels.py 做三通道正式裁定。

用法
    python tools/_verdict.py 78YKNod5
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "foundation"))

import channels  # noqa: E402
from brain_client import BrainClient  # noqa: E402


def main(argv=None) -> int:
    aids = argv or sys.argv[1:] or ["78YKNod5"]
    c = BrainClient(); c.login()
    for aid in aids:
        r = c.get(f"https://api.worldquantbrain.com/alphas/{aid}/check")
        if r.status_code != 200 or not r.text.strip():
            print(aid, "check 未就绪", r.status_code)
            continue
        checks = (r.json().get("is") or {}).get("checks") or []
        print(f"=== {aid}（{len(checks)} 项）===")
        for ch in ("REGULAR", "PP", "PPAC"):
            try:
                v = channels.assess_channel(checks, ch)
            except TypeError:
                v = channels.assess_channel(checks, channel=ch)
            print(f"  {ch:<8}{v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
