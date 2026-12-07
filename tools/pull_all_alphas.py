# -*- coding: utf-8 -*-
"""从 BRAIN 全量拉 UNSUBMITTED alpha（列表端点带完整 is.* 指标），落盘 jsonl。

只 GET /users/self/alphas，不碰 /check，不会重置任何提交检查。
"""
import sys, json, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient

API = "https://api.worldquantbrain.com"
OUT = ROOT / "30_runs" / "platform_alphas.jsonl"


def main():
    c = BrainClient(); c.login()
    rows, off, page = [], 0, 0
    while off < 10500:
        url = (f"{API}/users/self/alphas?limit=100&offset={off}"
               f"&order=-is.fitness&status=UNSUBMITTED")
        r = c._request("GET", url)
        if r.status_code != 200:
            print(f"  ! offset={off} -> {r.status_code} {r.text[:120]}")
            break
        j = r.json()
        res = j.get("results") or []
        if not res:
            break
        for a in res:
            isd = a.get("is") or {}
            reg = a.get("regular") or {}
            st = a.get("settings") or {}
            rows.append({
                "id": a.get("id"),
                "code": reg.get("code"),
                "sharpe": isd.get("sharpe"),
                "fitness": isd.get("fitness"),
                "turnover": isd.get("turnover"),
                "margin": isd.get("margin"),
                "returns": isd.get("returns"),
                "drawdown": isd.get("drawdown"),
                "longCount": isd.get("longCount"),
                "shortCount": isd.get("shortCount"),
                "pnl": isd.get("pnl"),
                "stage": a.get("stage"),
                "created": a.get("dateCreated"),
                "mode": st.get("simulationMode"),
                "region": st.get("region"),
                "universe": st.get("universe"),
                "delay": st.get("delay"),
                "decay": st.get("decay"),
                "neut": st.get("neutralization"),
                "truncation": st.get("truncation"),
                "checks": isd.get("checks") or [],
            })
        off += 100
        page += 1
        if page % 20 == 0:
            print(f"  ...{off} 条", flush=True)
        time.sleep(0.35)
    OUT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    print(f"done: {len(rows)} 条 -> {OUT}")


if __name__ == "__main__":
    main()
