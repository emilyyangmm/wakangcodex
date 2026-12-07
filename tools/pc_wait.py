# -*- coding: utf-8 -*-
"""长轮询读 PROD_CORRELATION。

pc_read.py 只重试 15 次（约 45 秒），但平台算 PC 实际排队要 30 分钟以上：
端点会一直返回 200 + Retry-After + 空 body（= 计算中），而不是报错。
本脚本按 20 秒一轮持续轮询，直到拿到 max 或超时。

用法：
    ./py.cmd tools/pc_wait.py npaGQLPE d5aJo30v --minutes 20
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="+")
    ap.add_argument("--minutes", type=float, default=20.0)
    ap.add_argument("--interval", type=float, default=20.0)
    a = ap.parse_args()

    c = BrainClient(); c.login()
    pending = list(dict.fromkeys(a.ids))
    done: dict[str, float] = {}
    t0 = time.time()
    deadline = t0 + a.minutes * 60

    while pending and time.time() < deadline:
        for aid in list(pending):
            try:
                r = c._request("GET", f"{API}/alphas/{aid}/correlations/prod")
            except Exception as e:  # noqa: BLE001
                print(f"  {aid} 请求异常 {type(e).__name__}", flush=True)
                continue
            body = r.text.strip()
            if r.status_code == 200 and body:
                try:
                    mx = float(json.loads(body).get("max"))
                except Exception:
                    continue
                done[aid] = mx
                pending.remove(aid)
                flag = "PASS" if mx <= 0.70 else "FAIL"
                print(f"✅ {aid}  PC={mx:.4f}  {flag}", flush=True)
            else:
                print(f"  {aid} 计算中 (status={r.status_code}, retry={r.headers.get('Retry-After')})", flush=True)
        if pending:
            el = int(time.time() - t0)
            print(f"[{el}s] 还有 {len(pending)} 条未就绪，{a.interval:.0f}s 后再查", flush=True)
            time.sleep(a.interval)

    print("\n=== 结果 ===")
    for aid in a.ids:
        if aid in done:
            mx = done[aid]
            print(f"{aid:<12} PC={mx:.4f}  {'PASS' if mx <= 0.70 else 'FAIL'}")
        else:
            print(f"{aid:<12} 超时未就绪")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
