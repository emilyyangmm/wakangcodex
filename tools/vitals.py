# -*- coding: utf-8 -*-
"""候选体检：PC（免费端点）+ SELF_CORRELATION（免费端点），不发 /check。

用法
    ./py.cmd -u tools/vitals.py 2r5JGPkJ 9qlJGqLq KPgkVPax ...
    ./py.cmd -u tools/vitals.py --from-us291        # 自动取 us291 有信号但缺 PC 的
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


def read_pc(s, aid: str, tries: int = 8):
    """GET /alphas/{id}/correlations/prod → js['max'] 就是 PC。"""
    url = f"{API}/alphas/{aid}/correlations/prod"
    for i in range(tries):
        r = s.get(url)
        if r.status_code == 200:
            try:
                js = r.json()
            except Exception:  # noqa: BLE001
                js = {}
            if js.get("max") is not None:
                return js["max"]
            return None
        if r.status_code == 429:
            time.sleep(min(10 + i * 5, 45))
            continue
        ra = r.headers.get("Retry-After")
        time.sleep(min(float(ra) if ra else 5 + i * 3, 30))
    return None


def read_sc(s, aid: str, tries: int = 6):
    url = f"{API}/alphas/{aid}/self-correlation"
    for i in range(tries):
        r = s.get(url)
        if r.status_code == 200:
            try:
                return r.json().get("value")
            except Exception:  # noqa: BLE001
                return None
        if r.status_code == 429:
            time.sleep(min(10 + i * 5, 45))
            continue
        ra = r.headers.get("Retry-After")
        time.sleep(min(float(ra) if ra else 4 + i * 3, 30))
    return None


def us291_pending() -> list[tuple[str, str]]:
    rows = json.loads((ROOT / "30_runs/us291_a/pc_join.json").read_text(encoding="utf-8"))
    out = []
    for r in rows:
        if (r.get("sh") or 0) <= 0:
            continue
        if r.get("pc") is None:
            out.append((r.get("alpha"), r.get("field")))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--from-us291", action="store_true")
    args = ap.parse_args()

    targets: list[tuple[str, str]] = [(a, "") for a in args.ids]
    if args.from_us291:
        targets += us291_pending()
    if not targets:
        print("没有目标")
        return

    c = BrainClient()
    print(f"{'alpha':<10} {'field':<40} {'PC':>7} {'SC':>7}  判定")
    for aid, fld in targets:
        pc = read_pc(c.s, aid)
        time.sleep(1.0)
        sc = read_sc(c.s, aid)
        time.sleep(1.0)
        verdict = []
        if pc is None:
            verdict.append("PC读不到")
        elif pc <= 0.70:
            verdict.append("PC PASS")
        else:
            verdict.append(f"PC超 {pc - 0.70:+.3f}")
        if sc is not None:
            verdict.append("SC PASS" if sc <= 0.70 else f"SC超 {sc - 0.70:+.3f}")
        print(f"{aid:<10} {fld[:40]:<40} "
              f"{(f'{pc:.4f}' if pc is not None else '-'):>7} "
              f"{(f'{sc:.4f}' if sc is not None else '-'):>7}  {' / '.join(verdict)}")


if __name__ == "__main__":
    main()
