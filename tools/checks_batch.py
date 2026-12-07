# -*- coding: utf-8 -*-
"""批量读多个批次的 is.checks（不走 /check，无排队、无频率限制）。

用法
    python tools/checks_batch.py usa_insider_ladder usa_insider_ladder2 usa_insider_adv20 ...
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

KEYS = ("LOW_SHARPE", "LOW_FITNESS", "LOW_SUB_UNIVERSE_SHARPE",
        "IS_LADDER_SHARPE", "CLUSTER_TEST", "SELF_CORRELATION")


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        print(__doc__)
        return 1
    c = BrainClient()
    c.login()
    for batch in argv:
        p = ROOT / "30_runs" / batch / "ids.json"
        if not p.exists():
            print(f"== {batch}: 无 ids.json")
            continue
        rows = json.loads(p.read_text(encoding="utf-8"))
        print(f"===== {batch}")
        print(f"{'tag':16s} {'alpha':10s} {'sh':>5s} {'fit':>5s} {'ladder':>7s} "
              f"{'lim':>5s} {'res':6s} {'subU':>6s} {'cluster':>7s}")
        for r in rows:
            aid = r.get("alpha_id")
            if not aid:
                continue
            d = c.get_alpha_details(aid)
            is_ = d.get("is") or {}
            ch = {x.get("name"): x for x in (is_.get("checks") or [])}
            lad = ch.get("IS_LADDER_SHARPE") or {}
            sub = ch.get("LOW_SUB_UNIVERSE_SHARPE") or {}
            clu = ch.get("CLUSTER_TEST") or {}
            v = lad.get("value")
            print(f"{r.get('tag', ''):16s} {aid:10s} {is_.get('sharpe') or 0:5.2f} "
                  f"{is_.get('fitness') or 0:5.2f} "
                  f"{(v if v is not None else 0):7.2f} {lad.get('limit') or 0:5.2f} "
                  f"{str(lad.get('result')):6s} {sub.get('value') or 0:6.2f} "
                  f"{clu.get('value') or 0:7.2f}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
