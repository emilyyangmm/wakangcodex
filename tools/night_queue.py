# -*- coding: utf-8 -*-
"""隔夜守望队列：锁空闲时接手续跑探针批次，被占用时让路，到点自动停。

设计
    - 每轮检查 .wave.lock：有活引擎（进程存活或心跳未过期）→ 让路，睡 2 分钟再看
    - 否则挑第一个仍有待跑的批次，调 wave.py run --resume（它自己持锁、跑完释放）
    - 到 deadline 或全部跑完即退出
    - 全程写日志 30_runs/night_queue.log，便于次日复盘

用法
    python tools/night_queue.py --until "2026-11-21 07:00"
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "30_runs"
LOCK = ROOT / ".wave.lock"
LOG = RUNS / "night_queue.log"
PY = ROOT / "py.cmd"

QUEUE = ["p_news12", "p_pv20", "p_risk62",
         "p_sentiment23", "p_fundamental72", "p_pv98", "p_other466", "p_model262"]


def log(msg: str) -> None:
    line = f"{datetime.now():%H:%M:%S}  {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def pid_alive(pid: int) -> bool:
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            k.OpenProcess.restype = wintypes.HANDLE
            k.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            k.CloseHandle.argtypes = (wintypes.HANDLE,)
            h = k.OpenProcess(0x00100000, False, int(pid))
            if not h:
                return ctypes.get_last_error() != 87
            try:
                return k.WaitForSingleObject(h, 0) != 0
            finally:
                k.CloseHandle(h)
        except Exception:  # noqa: BLE001
            return True
    try:
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except Exception:  # noqa: BLE001
        return False


def lock_busy() -> tuple[bool, str]:
    if not LOCK.exists():
        return False, "无锁"
    try:
        info = json.loads(LOCK.read_text(encoding="utf-8"))
        pid = int(info.get("pid"))
        ts = float(info.get("ts", 0))
    except Exception:  # noqa: BLE001
        return False, "锁文件不可解析，视为空闲"
    age = (time.time() - ts) / 60
    if pid_alive(pid):
        return True, f"活引擎 pid {pid}（心跳 {age:.1f} 分钟前）"
    return False, f"死进程 pid {pid} 残留锁"


def newest_mtime() -> float:
    """所有批次里最新的 results 更新时间，用于判断引擎是否仍在产出。"""
    best = 0.0
    for p in RUNS.glob("wave_*/results.jsonl"):
        try:
            best = max(best, p.stat().st_mtime)
        except OSError:
            continue
    return best


def pending(tag: str) -> tuple[int, int]:
    d = RUNS / f"wave_{tag}"
    jp, rp = d / "jobs.jsonl", d / "results.jsonl"
    if not jp.exists():
        return 0, 0
    jobs = [json.loads(x) for x in jp.read_text(encoding="utf-8").splitlines() if x.strip()]
    latest = {}
    if rp.exists():
        for ln in rp.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                try:
                    r = json.loads(ln)
                    latest[r.get("job")] = r
                except Exception:  # noqa: BLE001
                    pass
    done = sum(1 for j in jobs
               if (latest.get(j["job"]) or {}).get("status") in ("OK", "REUSED")
               and (latest.get(j["job"]) or {}).get("sharpe") is not None)
    return len(jobs) - done, len(jobs)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--until", default="07:00", help="截止时间，如 2026-11-21 07:00")
    ap.add_argument("--idle-sleep", type=int, default=120)
    ap.add_argument("--quiet-min", type=int, default=45,
                    help="全场无新结果超过这么多分钟才接手（给用户脚本优先权）")
    a = ap.parse_args()

    try:
        deadline = datetime.strptime(a.until, "%Y-%m-%d %H:%M")
    except ValueError:
        now = datetime.now()
        hh, mm = map(int, a.until.split(":"))
        deadline = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if deadline <= now:
            deadline = deadline.replace(day=now.day + 1)

    log(f"守望队列启动，截止 {deadline:%Y-%m-%d %H:%M}，批次 {len(QUEUE)} 个")
    stall_since = None
    while datetime.now() < deadline:
        busy, why = lock_busy()
        if busy:
            mt = newest_mtime()
            idle_min = (time.time() - mt) / 60 if mt else 999
            if idle_min >= a.quiet_min:
                # 心跳还在但 30 分钟无任何新结果 ⇒ 引擎已卡死，接管以保住整夜
                log(f"接管：{why}，但已 {idle_min:.0f} 分钟无新结果（阈值 {a.quiet_min}），判定卡死，删除锁继续")
                try:
                    LOCK.unlink()
                except OSError:
                    pass
                stall_since = None
                continue
            log(f"让路：{why}；最近产出 {idle_min:.1f} 分钟前")
            time.sleep(a.idle_sleep)
            continue

        mt = newest_mtime()
        quiet = (time.time() - mt) / 60 if mt else 999
        if quiet < a.quiet_min:
            log(f"让路：锁空闲，但最近产出 {quiet:.1f} 分钟前（阈值 {a.quiet_min} 分），用户脚本优先")
            time.sleep(a.idle_sleep)
            continue

        target = None
        for tag in QUEUE:
            left, total = pending(tag)
            if left > 0:
                target = (tag, left, total)
                break
        if target is None:
            log("全部批次完成，退出")
            return 0

        tag, left, total = target
        log(f"接手 {tag}：待跑 {left}/{total}")
        cmd = [str(PY), "-u", str(ROOT / "tools" / "wave.py"), "run", tag,
               "--workers", "1", "--batch", "4", "--resume"]
        try:
            rc = subprocess.call(cmd, cwd=str(ROOT), stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            log(f"{tag} 结束 rc={rc}")
        except Exception as e:  # noqa: BLE001
            log(f"{tag} 调用失败：{e}")
        time.sleep(10)

    log("到达截止时间，退出")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
