# -*- coding: utf-8 -*-
"""批量回测流水线：把「生成 / 提交 / 收集」拆成三段，跑满平台配额。

为什么要有这个
    以前的 run.py 是「提交一批 → 等全部出结果 → 再提交下一批」，
    AI 的思考时间和回测排队时间串在一起，一天只能跑 200~300 条。
    平台的并发上限是 3~4 个 chunk，multi-sim 一次可发 10 条，
    所以正确做法是：**提交完立刻发下一批，结果最后统一收**。

用法
    # 1) 只提交（不等待），把 simulation url 落到 pending.jsonl
    python tools/run_pool.py submit 20_batches/big.json --workers 3

    # 2) 收集所有未完成的（可反复运行，幂等）
    python tools/run_pool.py collect 30_runs/big

字段约定
    输入 spec 与本项目其他 batch 相同（tag/fields/cases/settings），
    cases 可以上千条；本工具按 10 条一组自动分块。
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402
sys.path.insert(0, str(ROOT / "tools"))
import state  # noqa: E402

API = "https://api.worldquantbrain.com"
CHUNK = 10  # 平台一次 multi-sim 最多 10 个 children（课程口径：8 卡槽 × 10 条 = 一次推 80 条）
# 与别人共用账号时（例：对方 4 槽 GLB / 我 4 槽 USA），必须 --chunk 4，
# 否则一个 chunk 就吃掉 4 个卡槽，对方立刻 429。


def _safe_get(c, url, tries: int = 4):
    """带重试的 GET：SSL 断连 / 连接重置在长跑里很常见，不能让它崩掉整个批次。"""
    last = None
    for i in range(tries):
        try:
            return c.get(url)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 + i * 5)
    raise last if last else RuntimeError("get failed")


def _make_payload(spec: dict, case: dict) -> dict:
    settings = dict(spec["settings"])
    settings.update(case.get("settings") or {})
    return {
        "type": "REGULAR",
        "settings": settings,
        "regular": case["expr"],
    }


def cmd_submit(args) -> int:
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    out_dir = ROOT / "30_runs" / spec["tag"]
    out_dir.mkdir(parents=True, exist_ok=True)
    pending = out_dir / "pending.jsonl"

    cases = spec["cases"]
    chunk_size = getattr(args, "chunk", None) or CHUNK
    chunks = [cases[i:i + chunk_size] for i in range(0, len(cases), chunk_size)]
    print(f"{spec['tag']}: {len(cases)} 条 → {len(chunks)} 个 chunk（chunk={chunk_size}），workers={args.workers}")

    c = BrainClient(); c.login()
    lock_writes = []

    def submit_one(idx_chunk):
        idx, chunk = idx_chunk
        payloads = []
        for case in chunk:
            p = _make_payload(spec, case)
            payloads.append((case["tag"], p))
        # 单条必须直接提交 dict。放进长度 1 的数组会被平台判 400：
        #   "Multi-simulations require multiple simulations in request array.
        #    Single simulations are required to be submitted as a single object"
        # 2026-11-24 加：settings 变体（universe/neutralization 不同）只能一条一批，
        # 因为 multi-sim 数组里所有子模拟共享第一条的 settings。
        body = payloads[0][1] if len(payloads) == 1 else [p for _, p in payloads]
        try:
            r = c._request("POST", f"{API}/simulations", json=body)
        except Exception as e:  # noqa: BLE001
            return idx, f"EXC {type(e).__name__}"
        if r.status_code >= 300:
            return idx, f"HTTP {r.status_code} {r.text[:120]}"
        loc = r.headers.get("Location") or ""
        j = {}
        try:
            j = r.json() if r.text.strip() else {}
        except Exception:  # noqa: BLE001
            j = {}
        sim = j.get("id") or loc.rsplit("/", 1)[-1]
        lock_writes.append({"chunk": idx, "sim": sim, "tags": [t for t, _ in payloads]})
        return idx, "OK"

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(submit_one, (i, ch)) for i, ch in enumerate(chunks)]
        done = 0
        for f in as_completed(futs):
            idx, status = f.result()
            done += 1
            if status != "OK":
                print(f"  chunk {idx}: {status}")
            if done % 10 == 0:
                print(f"  已提交 {done}/{len(chunks)} chunks  ({time.time()-t0:.0f}s)")

    pending.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lock_writes),
                       encoding="utf-8")
    print(f"提交完成 {len(lock_writes)}/{len(chunks)} chunks → {pending}")
    return 0


def cmd_collect(args) -> int:
    out_dir = ROOT / "30_runs" / args.tag
    pending_f = out_dir / "pending.jsonl"
    if not pending_f.exists():
        print("没有 pending.jsonl，先 submit")
        return 2
    rows = [json.loads(x) for x in pending_f.read_text(encoding="utf-8").splitlines() if x.strip()]
    c = BrainClient(); c.login()

    alpha_ids, missing = [], 0
    for r in rows:
        j_resp = c.get(f"{API}/simulations/{r['sim']}")
        if j_resp.status_code != 200:
            missing += 1
            continue
        try:
            j = j_resp.json()
        except Exception:  # noqa: BLE001
            missing += 1
            continue
        if j.get("status") != "COMPLETE":
            missing += 1
            continue
        # multi-sim 的返回是 children（子模拟 id），每个 child 才有 alpha
        kids = j.get("children")
        if kids:
            for kid in kids:
                kr = c.get(f"{API}/simulations/{kid}")
                if kr.status_code != 200:
                    continue
                try:
                    kj = kr.json()
                except Exception:  # noqa: BLE001
                    continue
                if kj.get("status") == "COMPLETE" and kj.get("alpha"):
                    alpha_ids.append(kj["alpha"])
        elif j.get("alpha"):
            alpha_ids.append(j["alpha"])

    (out_dir / "alpha_ids.json").write_text(
        json.dumps(alpha_ids, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"拿到 {len(alpha_ids)} 个 alpha；未完成 chunk {missing} → {out_dir / 'alpha_ids.json'}")

    if not alpha_ids:
        return 0

    # 逐条取指标（并发 5）
    def fetch(aid):
        r = c.get(f"{API}/alphas/{aid}")
        if r.status_code != 200:
            return None
        try:
            d = r.json()
        except Exception:  # noqa: BLE001
            return None
        i = d.get("is") or {}
        return {"alpha": aid, "sharpe": i.get("sharpe"), "fitness": i.get("fitness"),
                "turnover": i.get("turnover"), "margin": i.get("margin")}

    got = []
    with ThreadPoolExecutor(max_workers=5) as ex:
        for res in ex.map(fetch, alpha_ids):
            if res:
                got.append(res)
    got.sort(key=lambda x: -(x.get("sharpe") or -9))
    (out_dir / "results.json").write_text(json.dumps(got, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    hit = [x for x in got if (x.get("sharpe") or 0) >= 1.58 and (x.get("fitness") or 0) >= 1.0]
    print(f"指标已收 {len(got)} 条；其中 Sharpe≥1.58 且 Fitness≥1.0 的 **{len(hit)}** 条")
    for x in hit[:10]:
        print(f"   {x['alpha']}  sh={x['sharpe']} fit={x['fitness']} tvr={x['turnover']}")
    return 0


def cmd_pump(args) -> int:
    """多 worker 泵：N 个 worker，各自「提交一个 chunk → 等完成 → 取下一个」。

    为什么这么设计
        平台限的是**并发 multi-sim 请求数（8）**，不是子模拟总数（见 throughput.md）。
        每个 worker 同一时刻只有 1 个请求在飞，所以
            workers × chunk ≤ 8 × 10
        都不会 429；而吞吐随 worker 数上升。
        （2026-11-17 实测：一次 POST 41 个 chunk 会 429 风暴，只剩 2 个成功。）
    """
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    out_dir = ROOT / "30_runs" / spec["tag"]
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = spec["cases"]
    chunk_size = getattr(args, "chunk", None) or CHUNK
    chunks = [cases[i:i + chunk_size] for i in range(0, len(cases), chunk_size)]
    workers = max(1, int(getattr(args, "workers", 1) or 1))
    print(f"{spec['tag']}: {len(cases)} 条 → {len(chunks)} 个 chunk"
          f"（chunk={chunk_size}, workers={workers}, 并发≈{workers * chunk_size} 条）")

    lock = threading.Lock()
    cursor = [0]
    total = {"alpha": 0, "done": 0}
    pending_rows: list[dict] = []
    t0 = time.time()
    failures = {"give_up": 0}

    def take_chunk():
        with lock:
            if cursor[0] >= len(chunks):
                return None
            idx = cursor[0]
            cursor[0] += 1
            return idx, chunks[idx]

    def one_worker():
        c = BrainClient(); c.login()
        while True:
            got = take_chunk()
            if got is None:
                return
            idx, chunk = got
            # 单条必须直接提交 dict（长度 1 的数组会被平台判 400）。
            # 2026-11-24 加：settings 变体只能一条一批 —— multi-sim 数组里
            # 所有子模拟共享第一条的 settings。
            _payloads = [_make_payload(spec, case) for case in chunk]
            body = _payloads[0] if len(_payloads) == 1 else _payloads
            r = None
            for attempt in range(15):
                r = c._request("POST", f"{API}/simulations", json=body)
                if r.status_code < 300:
                    break
                txt = (r.text or "")[:120]
                if r.status_code == 429 or "CONCURRENT" in txt:
                    # 与对方共用账号时槽位可能被长期占满：退避要够长、次数要够多，
                    # 否则整批会被判「放弃」（2026-11-18 实测 11 分钟全 429）。
                    wait_s = min(30 * (attempt + 1), 180)
                    print(f"  chunk {idx}: 429，退避 {wait_s}s（第 {attempt+1} 次）", flush=True)
                    time.sleep(wait_s)
                    continue
                print(f"  chunk {idx}: HTTP {r.status_code} {txt}")
                time.sleep(5)
                break
            if r is None or r.status_code >= 300:
                with lock:
                    failures["give_up"] += 1
                print(f"  chunk {idx}: 放弃")
                continue
            try:
                j = r.json() if r.text.strip() else {}
            except Exception:  # noqa: BLE001
                j = {}
            sim = j.get("id") or (r.headers.get("Location") or "").rsplit("/", 1)[-1]
            kind = state.classify(r)
            state.event(kind, tag=spec["tag"], chunk=idx, sim=sim,
                        detail="" if kind == "ok" else r.text[:160])
            with lock:
                pending_rows.append({"chunk": idx, "sim": sim,
                                     "tags": [x["tag"] for x in chunk]})

            deadline = time.time() + args.wait
            got_n = 0
            while time.time() < deadline:
                time.sleep(args.poll)
                try:
                    k = _safe_get(c, f"{API}/simulations/{sim}")
                except Exception:
                    continue
                if k.status_code != 200:
                    continue
                try:
                    kj = k.json()
                except Exception:  # noqa: BLE001
                    continue
                if kj.get("status") == "COMPLETE":
                    got_n = len(kj.get("children") or [])
                    break
            with lock:
                total["alpha"] += got_n
                total["done"] += 1
                elapsed = time.time() - t0
                rate = total["alpha"] / elapsed * 60 if elapsed else 0
                print(f"  [{total['done']}/{len(chunks)}] chunk {idx} 完成 +{got_n} 条，"
                      f"累计 {total['alpha']}，{elapsed:.0f}s，{rate:.1f} 条/分钟")
                state.set_state(tag=spec["tag"], stage="pump",
                                chunk_done=total["done"], chunk_total=len(chunks),
                                alphas=total["alpha"], rate_per_min=round(rate, 2))

    threads = [threading.Thread(target=one_worker, daemon=True) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    pending_rows.sort(key=lambda x: x["chunk"])
    (out_dir / "pending.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in pending_rows), encoding="utf-8")
    print(f"泵跑完：{len(pending_rows)}/{len(chunks)} chunks，约 {total['alpha']} 条，"
          f"放弃 {failures['give_up']} → {out_dir}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    s1 = sub.add_parser("submit")
    s1.add_argument("spec")
    s1.add_argument("--workers", type=int, default=3)
    s1.add_argument("--chunk", type=int, default=CHUNK, help="每个 multi-sim 的子模拟数；共用账号时设 4")
    s1.set_defaults(func=cmd_submit)

    s2 = sub.add_parser("collect")
    s2.add_argument("tag")
    s2.set_defaults(func=cmd_collect)

    s3 = sub.add_parser("pump")
    s3.add_argument("spec")
    s3.add_argument("--wait", type=int, default=600, help="单个 chunk 最长等待秒数")
    s3.add_argument("--poll", type=int, default=15, help="轮询间隔秒数")
    s3.add_argument("--workers", type=int, default=1, help="并发 chunk 数；共用账号时 4")
    s3.add_argument("--chunk", type=int, default=CHUNK, help="每个 multi-sim 的子模拟数；共用账号时设 4")
    s3.set_defaults(func=cmd_pump)

    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
