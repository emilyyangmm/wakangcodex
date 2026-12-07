# -*- coding: utf-8 -*-
"""重启前核对：在途任务、state 与 jobs 是否同步、额度是否真干。

用法：.\\py.cmd tools\\preflight_restart.py [计划名，默认 usa_d1_sweet]

为什么要有（用户 2026-11-28 审查 + 总纲 11-26 教训）
    重启前如果 state.json 里的 inflight 和 jobs.jsonl 不同步，会出现：
    作业编号撞号、结果错配、以及「以为投过其实没投」的重复投递。
    这个脚本只读，不改任何东西，给你一个「能不能现在重启」的判断。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "lib"))
os.chdir(ROOT)

SIM_HARD_TIMEOUT = 3600


def read_jsonl(p):
    out = []
    if not Path(p).exists():
        return out
    for line in Path(p).read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def main(name="usa_d1_sweet"):
    run_dir = ROOT / "30_runs" / f"smart_{name}"
    wave_dir = ROOT / "30_runs" / f"wave_sm_{name}"
    state_path = run_dir / "state.json"
    if not state_path.exists():
        print(f"找不到 {state_path}")
        return 2
    st = json.loads(state_path.read_text(encoding="utf-8"))
    jobs = read_jsonl(wave_dir / "jobs.jsonl")
    job_ids = {j.get("job") for j in jobs if j.get("job")}
    results = {r.get("job"): r for r in read_jsonl(wave_dir / "results.jsonl") if r.get("job")}

    now = time.time()
    inflight = st.get("inflight") or {}
    batches = st.get("batches") or {}
    pending = st.get("pending") or []
    attempts = st.get("attempts") or {}

    print("=" * 66)
    print(f"计划 {name}   状态文件 {state_path.relative_to(ROOT)}")
    print("=" * 66)
    print(f"inflight {len(inflight)}   batches {len(batches)}   pending {len(pending)}   attempts {len(attempts)}")

    # 1. inflight 里的 job 是否都还在 jobs 里
    orphan = [j for j in inflight if j not in job_ids]
    print(f"\n[1] inflight 指向 jobs.jsonl 里不存在的作业：{len(orphan)}")
    for j in orphan[:5]:
        print("     ", j)

    # 2. inflight 已经拿到 alpha 却没落到 results（结果会丢）
    lost = []
    for jid, rec in inflight.items():
        if rec.get("alpha") and jid in results:
            lost.append((jid, rec.get("alpha")))
    print(f"[2] inflight 有 alpha 但 results 已有记录（重复/未清理）：{len(lost)}")

    # 3. 年龄分布：超过硬超时的应该已经被释放，还留着就是卡住
    stale = []
    for jid, rec in inflight.items():
        age = now - (rec.get("sent_at") or now)
        if age > SIM_HARD_TIMEOUT:
            stale.append((jid, int(age // 60), rec.get("phase")))
    print(f"[3] 超过硬超时({SIM_HARD_TIMEOUT // 60}分钟)仍在 inflight：{len(stale)}")
    for jid, mins, phase in sorted(stale, key=lambda x: -x[1])[:8]:
        print(f"      {jid}  {mins} 分钟  phase={phase}")

    # 4. 额度
    rl = st.get("ratelimit") or {}
    fresh = rl.get("at") and (now - rl["at"]) < 600
    print(f"\n[4] 平台额度读数 remaining={rl.get('remaining')} reset={rl.get('reset')} "
          f"({int((rl.get('reset') or 0) // 60)} 分钟后重置)  {'新鲜' if fresh else '已过期'}")
    print(f"    quota_sleep_until={st.get('quota_sleep_until')}")
    print(f"    本地计数 counters={json.dumps(st.get('counters'), ensure_ascii=False)}")

    # 5. 结论
    print("\n" + "-" * 66)
    blockers = []
    if orphan:
        blockers.append(f"{len(orphan)} 条 inflight 是孤儿（jobs 里没有）")
    if stale:
        blockers.append(f"{len(stale)} 条 inflight 超过硬超时仍未释放")
    if inflight and not blockers:
        print(f"在途 {len(inflight)} 条都在正常窗口内 —— 建议等它们走完再重启（最长 "
              f"{SIM_HARD_TIMEOUT // 60} 分钟会被硬超时兜底释放）。")
    elif blockers:
        print("不建议现在重启：")
        for b in blockers:
            print("   -", b)
        print("   先让 worker 自己把这些跑完/释放，再重启。")
    else:
        print("inflight 为空 —— 可以安全重启。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else "usa_d1_sweet"))
