# -*- coding: utf-8 -*-
"""用 fitness 细网格绕开「最多翻 1000 条」的限制，全量拉 UNSUBMITTED alpha。

平台限制：offset 最大 1000，超过报 400。按 is.fitness 区间切片，每片 <1000。
流式追加写盘，中断不丢已有数据。只 GET，不碰 /check。
"""
import sys, json, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

API = "https://api.worldquantbrain.com"
OUT = ROOT / "30_runs" / "platform_alphas.jsonl"

GRID = [round(0.8 + 0.1 * i, 1) for i in range(23)]  # 0.8 .. 3.0
GRID.append(None)


def slim(a):
    isd, reg, st = a.get("is") or {}, a.get("regular") or {}, a.get("settings") or {}
    return {
        "id": a.get("id"), "type": a.get("type"), "code": reg.get("code"),
        "sharpe": isd.get("sharpe"), "fitness": isd.get("fitness"),
        "turnover": isd.get("turnover"), "margin": isd.get("margin"),
        "returns": isd.get("returns"), "drawdown": isd.get("drawdown"),
        "longCount": isd.get("longCount"), "shortCount": isd.get("shortCount"),
        "pnl": isd.get("pnl"), "stage": a.get("stage"), "created": a.get("dateCreated"),
        "mode": st.get("simulationMode"), "region": st.get("region"),
        "universe": st.get("universe"), "delay": st.get("delay"),
        "decay": st.get("decay"), "neut": st.get("neutralization"),
        "truncation": st.get("truncation"), "checks": isd.get("checks") or [],
    }


def main():
    c = BrainClient(); c.login()
    seen = set()
    if OUT.exists():
        for line in OUT.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    seen.add(json.loads(line)["id"])
                except Exception:
                    pass
    print(f"已有 {len(seen)} 条，增量续拉", flush=True)

    total = 0
    with OUT.open("a", encoding="utf-8") as fh:
        for i, lo in enumerate(GRID):
            hi = GRID[i + 1] if i + 1 < len(GRID) else None
            off, got, new = 0, 0, 0
            while off < 1000:
                url = (f"{API}/users/self/alphas?limit=100&offset={off}"
                       f"&order=-is.fitness&status=UNSUBMITTED&is.fitness>={lo}")
                if hi is not None:
                    url += f"&is.fitness<{hi}"
                r = c._request("GET", url)
                if r.status_code != 200:
                    print(f"    ! [{lo},{hi}) off={off} -> {r.status_code}", flush=True)
                    break
                res = (r.json().get("results") or [])
                if not res:
                    break
                for a in res:
                    if a.get("id") in seen:
                        continue
                    seen.add(a.get("id"))
                    fh.write(json.dumps(slim(a), ensure_ascii=False) + "\n")
                    new += 1
                fh.flush()
                got += len(res)
                off += 100
                time.sleep(0.3)
                if len(res) < 100:
                    break
            total += new
            print(f"  [{lo},{hi}) 拉 {got} 新增 {new} 累计 {len(seen)}", flush=True)
    print(f"\ndone: 本轮新增 {total}，总计 {len(seen)} 条 -> {OUT}", flush=True)


if __name__ == "__main__":
    main()
