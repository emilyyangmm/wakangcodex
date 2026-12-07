# -*- coding: utf-8 -*-
"""看一条 alpha 的全套检查项 + 生产池相关性最高区间（≈PC）。

用法
    python tools/check_one.py akaZOYK2
    python tools/check_one.py akaZOYK2 --pc
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def pc_bin(c: BrainClient, aid: str, tries: int = 8) -> float | None:
    for _ in range(tries):
        r = c._request("GET", f"{API}/alphas/{aid}/correlations/prod")
        if r.text.strip():
            try:
                nz = [(lo, hi, n) for lo, hi, n in r.json().get("records", []) if n and n > 0]
            except Exception:
                return None
            return max(nz, key=lambda x: x[1])[0] if nz else None
        ra = r.headers.get("Retry-After")
        time.sleep(min(float(ra), 8) if ra else 3)
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("aid")
    ap.add_argument("--pc", action="store_true", help="同时读生产池相关性直方图")
    ap.add_argument("--tries", type=int, default=20)
    a = ap.parse_args(argv)

    c = BrainClient(); c.login()
    d = c.get_alpha_details(a.aid)
    is_ = d.get("is") or {}
    st = d.get("settings") or {}
    print(f"{a.aid}  status={d.get('status')}  submitted={d.get('dateSubmitted')}")
    print(f"  sh={is_.get('sharpe')} fit={is_.get('fitness')} tvr={is_.get('turnover')} "
          f"margin={round((is_.get('margin') or 0)*10000,2)}bp  ops={(d.get('regular') or {}).get('operatorCount')}")
    print(f"  settings: decay={st.get('decay')} univ={st.get('universe')} "
          f"neut={st.get('neutralization')} nan={st.get('nanHandling')} maxTrade={st.get('maxTrade')}")

    j = c._check_poll(a.aid, max_iter=a.tries)
    if not j:
        print("  /check 未返回（仍在排队）")
    else:
        checks = j.get("is", {}).get("checks", [])
        fails = [x.get("name") for x in checks if x.get("result") == "FAIL"]
        print(f"  /check: {len(checks)} 项  FAIL={fails or '无'}")
        for x in checks:
            print(f"    {x.get('name'):<32}{str(x.get('result')):<9}{str(x.get('value')):>9} / {x.get('limit')}")

    if a.pc:
        print(f"  生产池相关性最高区间（≈PC）: {pc_bin(c, a.aid)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
