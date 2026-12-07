# -*- coding: utf-8 -*-
"""整夜保活守护：确认两个计划一直在跑，死了就拉起来。

为什么需要这个（2026-11-27 实测）
    USA 的 watchdog 在 15:01 就死了，但 worker 一直跑到 18:02 还在跑 ——
    也就是说**一旦那个 worker 退出，就再没有任何东西会把它拉起来**，
    整夜就停在那里。用户要求「保证晚上不要停」。
    smart_watchdog.py 本身有守护 worker 的逻辑，但它自己会死（无窗口 / 被 systemd 之外的
    原因终止 / 异常退出），且它死时不会通知任何人。

做法（不依赖任何窗口，独立后台进程）
    每 60 秒检查一次：
      1. 每个计划的 worker 进程在不在（按 lock 文件里的 pid）
      2. 不在 ⇒ 重新拉起（走 py.cmd，和手动启动同一条路径）
      3. 顺手检查心跳文件是否过期，过期就记一条
    只用标准库，异常全部吞掉重试，永不退出。

用法（后台跑，日志写 30_runs/_night_guard.log）
    python tools/night_guard.py --plans usa_d1_sweet,asi_pp
    python tools/night_guard.py --check          # 只检查不拉起
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "30_runs"
LOG = RUNS / "_night_guard.log"
INTERVAL = 60


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def pid_alive(pid):
    if not pid:
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True, timeout=15)
        return str(pid) in (out.stdout or "")
    except Exception:
        return False


def worker_running(plan):
    """按【命令行】扫描真实进程，比 lock 里的 pid 可靠。

    2026-11-28 教训：lock 里的 pid 和真正在跑的 worker 可能不一致 ——
    night_guard 在我手动 restart 期间看到旧 pid 已死就再拉起一个，
    两个 worker 抢同一个 state.json 互相覆盖（我改的 free_cursor 被冲回 2449）。
    改成动态扫命令行里的 `--name <plan>`，只要有一个活着就绝不重复拉起。

    注意：项目路径含中文，subprocess 必须按 GBK 解码，否则
    UnicodeDecodeError 会让检测恒返回 False（实测踩过）。
    """
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
             "Select-Object -ExpandProperty CommandLine"],
            capture_output=True, timeout=30)
        text = (out.stdout or b"").decode("gbk", errors="ignore")
        for line in text.splitlines():
            if "smart_machine.py" in line and f"--name {plan}" in line:
                return True
    except Exception:
        pass
    return False


# 2026-11-27 实测：lock 文件名不统一 ——
#   USA 主线（不带 --name 启动）用的是 .smart_machine.lock
#   带 --name 的（asi_pp）用 .smart_<name>.lock
# 只按 .smart_<name>.lock 查会把活着的 USA 误判成 DEAD。
LOCK_NAMES = {
    "usa_d1_sweet": (".smart_machine.lock", ".smart_usa_d1_sweet.lock"),
    "asi_pp": (".smart_asi_pp.lock",),
}


def worker_pid(plan):
    """从 lock 文件读 worker 的 pid（按候选名单依次试）。"""
    for name in LOCK_NAMES.get(plan, (f".smart_{plan}.lock",)):
        p = RUNS / name
        if not p.exists():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("pid"):
                return d["pid"]
        except Exception:
            continue
    return None


def heartbeat_age(plan):
    p = RUNS / f"smart_{plan}" / "watchdog_heartbeat.json"
    if not p.exists():
        return None
    try:
        return time.time() - json.loads(p.read_text(encoding="utf-8")).get("ts", 0)
    except Exception:
        return None


def launch(plan, slots):
    """用和手动启动完全一样的路径拉起 worker。"""
    log(f"拉起 {plan}（slots={slots}）")
    try:
        pycmd = ROOT / "py.cmd"
        out = (RUNS / f"smart_{plan}" / "worker.log").open("a", encoding="utf-8")
        subprocess.Popen(
            ["cmd", "/c", str(pycmd), "-u", "tools\\smart_machine.py",
             "--run", "--slots", str(slots), "--name", plan],
            cwd=str(ROOT), stdout=out, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                           | getattr(subprocess, "DETACHED_PROCESS", 0))
        return True
    except Exception as e:
        log(f"拉起 {plan} 失败：{type(e).__name__}: {e}")
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plans", default="usa_d1_sweet,asi_pp")
    ap.add_argument("--slots", default="usa_d1_sweet=4,asi_pp=2")
    ap.add_argument("--check", action="store_true", help="只检查，不拉起")
    a = ap.parse_args()

    slot_map = {}
    for item in a.slots.split(","):
        if "=" in item:
            k, v = item.split("=", 1)
            slot_map[k.strip()] = int(v)
    plans = [p.strip() for p in a.plans.split(",") if p.strip()]

    log(f"night_guard 启动，守护 {plans}，间隔 {INTERVAL}s")
    rounds = 0
    while True:
        rounds += 1
        for plan in plans:
            try:
                pid = worker_pid(plan)
                alive = worker_running(plan) or pid_alive(pid)
                age = heartbeat_age(plan)
                prog_p = RUNS / f"smart_{plan}" / "progress.json"
                prog = {}
                if prog_p.exists():
                    try:
                        prog = json.loads(prog_p.read_text(encoding="utf-8"))
                    except Exception:
                        pass
                task = "alive" if alive else "DEAD"
                if rounds == 1 or not alive:
                    log(f"{plan}: worker={task} pid={pid} 心跳={age and round(age)}s "
                        f"cursor={prog.get('cursor')}/{prog.get('plan_fields')} "
                        f"付费={prog.get('paid_today')}/{prog.get('daily_cap')} "
                        f"免费={prog.get('free_cursor')}/{prog.get('free_total')}")
                if not alive and not a.check:
                    launch(plan, slot_map.get(plan, 4))
            except Exception as e:
                log(f"{plan}: 检查异常 {type(e).__name__}: {e}")
        if a.check:
            return 0
        time.sleep(INTERVAL)


if __name__ == "__main__":
    raise SystemExit(main())
