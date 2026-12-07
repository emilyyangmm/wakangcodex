"""Monitor and resume the USA/D1 Smart Machine without running a second worker.

2026-11-24 加卡死重启
    原版只在主脚本进程退出后重启；进程还活着但卡住（心跳不再更新）时只记日志。
    现在：主脚本锁的心跳超过 KILL_AFTER（10 分钟）没更新 ⇒ 判卡死 ⇒ 写 ALERT 和事件 ⇒ 结束该进程 ⇒
    30 秒后按原逻辑重启。主脚本在长循环里每 20 秒刷新一次心跳（smart_machine._beat），
    单次网络请求最长约 3 分钟，10 分钟足够区分「慢」和「卡死」。

    结束进程前必须确认是同一个进程（防 PID 被系统复用后误杀别的程序）：
      - 进程创建时间早于锁里最后一次心跳；创建时间晚于心跳 ⇒ PID 已被复用，原主脚本早已退出，
        只清理这把过期锁，不动这个进程；
      - 可执行文件名含 python；
      - 1 小时内最多强制结束 MAX_KILLS 次，超过就只告警不动手（避免反复杀、反复卡）。
    只在 Windows 上动手；其它系统只告警。
    强制结束对回测是安全的：投递前回执先落盘，重启后按完整表达式+设置查 BRAIN 历史对账，不会重复投递。

2026-11-24 并入防睡眠（取代 30_runs/keep_awake.ps1）
    守护运行期间调用 SetThreadExecutionState(ES_CONTINUOUS|ES_SYSTEM_REQUIRED)，阻止 Windows 因「空闲」进入睡眠；
    屏幕照常可以关。守护退出（含 Ctrl+C、异常）时撤销，系统恢复原电源策略。`--no-keep-awake` 关闭。
    每轮还会检查墙钟：两轮之间多出 2 分钟以上 ⇒ 记一次「系统暂停」（睡眠/休眠/进程被挂起），
    写 watchdog.log 和 _events.jsonl（kind=watchdog_gap），并给主脚本 10 分钟宽限——
    醒来时主脚本的心跳必然是旧的，不能当成卡死去杀。

    防不住的：合上笔记本盖子、按电源/睡眠键、开始菜单里点「睡眠」，这些是用户主动操作，Windows 不理会该请求；
    部分「新式待机（Modern Standby）」机器在电池供电且屏幕关闭时也可能照样待机。
    核对：管理员 PowerShell 运行 `powercfg /requests`，SYSTEM 一栏应列出 python.exe。
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime

import wave
from machine_runner import save_json

RUNS = wave.ROOT / "30_runs"
# 2026-11-26 17:10 换成甜点区计划（usa_d1_sweet）：四层撞车剔除 + alphas=0 全部踢出主 plan，
# 让蓝海字段只走免费队列（foundation/free_fields_usa_top3000_d1.json，已重排为 2449 个）。
# 旧的 usa_d1_ra 冻结为档案（它 6262 个字段里 2806 个落在 PC 撞死库、723 个在库黑名单）。
# 想换回或换新计划，只改这一行。RUN_NAME 会随 RUN 自动推出，必须一起传给主脚本，
# 否则 smart_machine.py 会用默认 --name usa_d1_smart 读回旧计划（日志写新目录、实际跑旧目录）。
RUN = RUNS / "smart_usa_d1_sweet"
RUN_NAME = RUN.name[len("smart_"):] if RUN.name.startswith("smart_") else RUN.name
WORKER_LOCKS = (".smart_machine.lock", ".alpha_machine.lock", ".overnight_machine.lock")
GUARD_LOCK = ".smart_watchdog.lock"
EXTRA_ARGS = []
DAILY_HOOK = None          # 每个配额日（北京时间 13:00 分界）跑一次的脚本，例如 tools/port_to_asi.py


def quota_day(ts):
    from datetime import timedelta, timezone  # noqa: PLC0415
    return datetime.fromtimestamp(ts - 13 * 3600, timezone(timedelta(hours=8))).strftime("%Y-%m-%d")


def use_plan(name):
    """守第二个计划（例如 ASI Power Pool）：目录、主脚本锁、守护锁都按计划名分开，跟 USA 主线的守护互不干扰。"""
    global RUN, RUN_NAME, WORKER_LOCKS, GUARD_LOCK  # noqa: PLW0603
    RUN = RUNS / f"smart_{name}"
    RUN_NAME = name
    WORKER_LOCKS = (f".smart_{name}.lock",)
    GUARD_LOCK = f".smart_watchdog_{name}.lock"
INTERVAL = 10
STALE_AFTER = 180          # 只用于状态显示
KILL_AFTER = 600           # 心跳超过 10 分钟没更新 ⇒ 判卡死
RETRY_AFTER = 30
MAX_KILLS = 3              # KILL_WINDOW 内最多强制结束几次
KILL_WINDOW = 3600
ALERT_EVERY = 600
GAP_AFTER = 120            # 两轮之间多出这么多秒 ⇒ 判为系统暂停
AWAKE_EVERY = 60           # 每分钟重申一次防睡眠请求（幂等）
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def keep_awake(on=True):
    """True=已请求保持唤醒 / False=调用失败 / None=非 Windows。只作用于调用线程，所以必须在主循环线程里调。"""
    if os.name != "nt":
        return None
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.SetThreadExecutionState.argtypes = (ctypes.c_uint32,)
    k.SetThreadExecutionState.restype = ctypes.c_uint32
    return k.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0)) != 0


def detect_gap(prev, now, interval=INTERVAL):
    """两轮之间多出的秒数超过 GAP_AFTER 时返回多出的秒数，否则 None。"""
    if prev is None:
        return None
    extra = now - prev - interval
    return extra if extra > GAP_AFTER else None


def lock_owner(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, OSError):
        return {}


def existing_worker():
    for name in WORKER_LOCKS:
        owner = lock_owner(RUNS / name)
        if owner.get("pid") and wave.EngineLock._pid_alive(owner["pid"]):
            return {**owner, "lock": name}
    return {}


# ── 进程身份（Windows）──────────────────────────────────────────────────
_EPOCH_AS_FILETIME = 116444736000000000
_QUERY = 0x1000            # PROCESS_QUERY_LIMITED_INFORMATION
_SYNC = 0x00100000         # SYNCHRONIZE
_TERMINATE = 0x0001


def _kernel():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.OpenProcess.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    k.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    k.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD))
    k.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    k.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    k.WaitForSingleObject.restype = wintypes.DWORD
    return ctypes, wintypes, k


def process_info(pid):
    """返回 {"alive", "created"(unix 秒), "image"}；拿不到的项为 None。非 Windows 返回 None。"""
    if os.name != "nt":
        return None
    ctypes, wintypes, k = _kernel()
    handle = k.OpenProcess(_QUERY | _SYNC, False, int(pid))
    if not handle:
        return {"alive": False, "created": None, "image": None}
    try:
        alive = k.WaitForSingleObject(handle, 0) != 0
        times = [wintypes.FILETIME() for _ in range(4)]
        created = None
        if k.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            ft = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
            created = (ft - _EPOCH_AS_FILETIME) / 1e7
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        image = buf.value if k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else None
        return {"alive": alive, "created": created, "image": image}
    finally:
        k.CloseHandle(handle)


def kill_process(pid):
    if os.name != "nt":
        return False
    _, _, k = _kernel()
    handle = k.OpenProcess(_TERMINATE | _SYNC, False, int(pid))
    if not handle:
        return False
    try:
        if not k.TerminateProcess(handle, 3):
            return False
        return k.WaitForSingleObject(handle, 15000) == 0
    finally:
        k.CloseHandle(handle)


def stuck_verdict(owner, now, info, kills, since=0.0):
    """纯判断，便于离线测试。返回 (action, reason)：ok / reused / alert / kill。
    since = 最近一次系统暂停结束的时间：心跳按 max(心跳, since) 起算，醒来后给主脚本完整的宽限期。"""
    ts = owner.get("ts")
    if not ts:
        return "ok", ""
    age = now - max(float(ts), float(since or 0))
    if age <= KILL_AFTER:
        return "ok", ""
    if info is None:
        return "alert", f"心跳 {age / 60:.0f} 分钟未更新；非 Windows，不自动结束进程"
    if not info.get("alive"):
        return "ok", ""                       # 已退出，交给原有重启逻辑
    created = info.get("created")
    if created is None or not info.get("image"):
        return "alert", f"心跳 {age / 60:.0f} 分钟未更新，但读不到 PID {owner['pid']} 的身份，不动手"
    if created > float(ts) + 1:
        return "reused", f"PID {owner['pid']} 创建于最后一次心跳之后，是被系统复用的 PID；原主脚本已退出"
    if "python" not in os.path.basename(info["image"]).lower():
        return "alert", f"PID {owner['pid']} 是 {os.path.basename(info['image'])}，不是 python，不动手"
    recent = [t for t in kills if now - t < KILL_WINDOW]
    if len(recent) >= MAX_KILLS:
        return "alert", (f"心跳 {age / 60:.0f} 分钟未更新；1 小时内已强制重启 {len(recent)} 次，"
                         "不再自动结束，请人工检查网络/代理/平台")
    return "kill", f"心跳 {age / 60:.0f} 分钟未更新（上限 {KILL_AFTER // 60} 分钟）"


def clear_stale_locks(pid, last_ts):
    """只删属于这个 PID、且心跳不晚于 last_ts 的主脚本锁。"""
    removed = []
    for name in WORKER_LOCKS:
        path = RUNS / name
        owner = lock_owner(path)
        if owner.get("pid") == pid and float(owner.get("ts") or 0) <= float(last_ts) + 1:
            try:
                path.unlink()
                removed.append(name)
            except OSError:
                pass
    return removed


def record_event(kind, **fields):
    row = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind,
           "tag": "sm_usa_d1_smart", **fields}
    with (RUNS / "_events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def rebuild_traversed(note):
    """重建 foundation/traversed_index.tsv（撞车地图），每天一次。

    为什么必须每天做
        字段池剔除「已跑穿字段」全靠这张表。它不更新，选字段用的就是旧结论，
        重复烧额度。2026-11-26 发现它停在 11-20 整整 6 天没人管，
        而且 smart_machine 的 families.jsonl（11-21 之后的主力产出）从来没被并进去。
    为什么不做增量
        全量重扫 30_runs 实测约 2 秒（42k 作业 / 9.6k 维度组合），增量维护的出错风险不值得省这 2 秒。
    """
    mark = RUNS / "traversed_built.json"
    today = datetime.now().astimezone().date().isoformat()
    if mark.exists():
        try:
            if json.loads(mark.read_text(encoding="utf-8")).get("day") == today:
                return
        except Exception:  # noqa: BLE001
            pass
    script = wave.ROOT / "tools" / "traversed_map.py"
    if not script.exists():
        return
    try:
        proc = subprocess.run([sys.executable, "-X", "utf8", str(script)],
                              cwd=wave.ROOT, capture_output=True, text=True, timeout=300)
        lines = (proc.stdout or "").strip().splitlines()
        note(f"撞车地图重建完成（返回码 {proc.returncode}）：{lines[0] if lines else '无输出'}")
        save_json(mark, {"day": today, "rc": proc.returncode})
    except Exception as exc:  # noqa: BLE001
        note(f"撞车地图重建失败：{type(exc).__name__}: {exc}")


def monitor(slots, guard, awake=True):
    worker = None
    retry_at = 0
    last_status = None
    kills, last_alert = [], 0
    prev_loop, resumed_at, last_gap = None, 0.0, None
    awake_state, awake_at = None, 0.0
    hook_proc, hook_state = None, (json.loads((RUN / "daily_hook.json").read_text(encoding="utf-8"))
                                   if (RUN / "daily_hook.json").exists() else {})
    with (RUN / "watchdog.log").open("a", encoding="utf-8", buffering=1) as log:
        def note(message):
            entry = f"[{datetime.now().astimezone().isoformat(timespec='seconds')}] {message}"
            print(entry, file=log, flush=True)
            print(entry, flush=True)

        def alert(message):
            with (RUN / "ALERT.txt").open("a", encoding="utf-8") as f:
                f.write(f"{datetime.now().astimezone().isoformat(timespec='seconds')} watchdog：{message}\n")

        # 启动即校一次撞车地图（当天已建过会直接返回），不依赖 daily hook 是否配置
        rebuild_traversed(note)

        def _loop():
            nonlocal worker, retry_at, last_status, last_alert, prev_loop, resumed_at, last_gap
            nonlocal awake_state, awake_at
            nonlocal hook_proc, hook_state
            while True:
                guard.heartbeat()
                now = time.time()
                gap = detect_gap(prev_loop, now)
                prev_loop = now
                if gap:
                    resumed_at, last_gap = now, round(gap / 60, 1)
                    note(f"检测到系统暂停约 {gap / 60:.0f} 分钟（睡眠/休眠或进程被挂起），主脚本给 {KILL_AFTER // 60} 分钟宽限")
                    record_event("watchdog_gap", minutes=last_gap, keep_awake=awake_state)
                if awake and now - awake_at >= AWAKE_EVERY:
                    awake_state, awake_at = keep_awake(True), now
                if DAILY_HOOK and (hook_proc is None or hook_proc.poll() is not None):
                    if hook_proc is not None:
                        note(f"每日任务结束，返回码 {hook_proc.returncode}（日志 {RUN / 'daily_hook.log'}）")
                        hook_proc = None
                    day = quota_day(now)
                    if hook_state.get("day") != day:
                        # 先重建撞车地图，保证今天的字段池用的是最新跑批结论
                        rebuild_traversed(note)
                        hook_state = {"day": day, "started": now, "script": DAILY_HOOK}
                        save_json(RUN / "daily_hook.json", hook_state)
                        with (RUN / "daily_hook.log").open("a", encoding="utf-8") as output:
                            output.write(f"\n===== {datetime.now().astimezone().isoformat(timespec='seconds')} =====\n")
                            output.flush()
                            hook_proc = subprocess.Popen(
                                [sys.executable, "-X", "utf8", "-u", str(wave.ROOT / DAILY_HOOK), "--name", RUN_NAME],
                                cwd=wave.ROOT, stdout=output, stderr=subprocess.STDOUT)
                        note(f"配额日 {day}：启动每日任务 {DAILY_HOOK}（PID {hook_proc.pid}）")
                owner = existing_worker()
                if owner:
                    try:
                        info = process_info(owner["pid"])
                    except Exception as exc:  # noqa: BLE001
                        info = {"alive": True, "created": None, "image": None}
                        note(f"读取进程信息失败：{type(exc).__name__}: {exc}")
                    action, reason = stuck_verdict(owner, now, info, kills, since=resumed_at)
                    if action == "kill":
                        note(f"主脚本卡死：{reason}；结束 PID {owner['pid']}")
                        alert(f"主脚本 PID {owner['pid']} 卡死（{reason}），已结束并在 {RETRY_AFTER} 秒后重启")
                        ok = kill_process(owner["pid"])
                        record_event("watchdog_kill", pid=owner["pid"], ok=ok, reason=reason)
                        kills.append(now)
                        if ok:
                            owner = {}
                            retry_at = now + RETRY_AFTER
                        else:
                            note(f"结束 PID {owner['pid']} 失败，下一轮再看")
                    elif action == "reused":
                        removed = clear_stale_locks(owner["pid"], owner["ts"])
                        note(f"{reason}；清理过期锁 {removed}")
                        record_event("watchdog_stale_lock", pid=owner["pid"], removed=removed)
                        owner = existing_worker()
                    elif action == "alert" and now - last_alert >= ALERT_EVERY:
                        last_alert = now
                        note(reason)
                        alert(reason)
                if worker is not None:
                    exit_code = worker.poll()
                    if exit_code is not None:
                        worker_pid = worker.pid
                        note(f"Worker PID {worker_pid} exited with code {exit_code}")
                        worker = None
                        # 2026-11-26「回测不能停」：原来 exit_code == 0 直接 return 0 退出守护，
                        # 于是 worker 正常收工（计划跑完）就把整条线停死 —— 18:29 实测停了 15 分钟没人管，
                        # 额度还剩 2855。现在不管什么退出码，一律隔 RETRY_AFTER 再拉起。
                        # 真要停：关掉这个守护窗口，或在面板点停止（面板会写 control.json 让守护放弃）。
                        record_event("worker_exit", pid=worker_pid, code=exit_code)
                        retry_at = max(retry_at, now + RETRY_AFTER)
                if worker is None and not owner and now >= retry_at:
                    with (RUN / "worker.log").open("a", encoding="utf-8") as output:
                        worker = subprocess.Popen(
                            [sys.executable, "-X", "utf8", "-u", str(wave.ROOT / "tools" / "smart_machine.py"),
                             "--run", "--slots", str(slots), "--name", RUN_NAME, *EXTRA_ARGS],
                            cwd=wave.ROOT, stdout=output, stderr=subprocess.STDOUT,
                        )
                    note(f"Started worker launcher PID {worker.pid}, slots={slots}, name={RUN_NAME}")
                age = round(now - owner["ts"]) if owner.get("ts") else None
                status = ("worker_heartbeat_stale" if age is not None and age > STALE_AFTER
                          else "worker_running" if owner else "starting" if worker else "retry_wait")
                if status != last_status:
                    note(status)
                    last_status = status
                save_json(RUN / "watchdog_heartbeat.json", {
                    "ts": now, "status": status, "slots": slots,
                    "worker_pid": owner.get("pid") or (worker.pid if worker else None),
                    "worker_heartbeat_age_seconds": age,
                    "kill_after_seconds": KILL_AFTER,
                    "kills_last_hour": len([t for t in kills if now - t < KILL_WINDOW]),
                    "keep_awake": awake_state, "last_gap_minutes": last_gap,
                    "last_gap_at": resumed_at or None,
                })
                time.sleep(INTERVAL)

        if awake:
            awake_state = keep_awake(True)
            awake_at = time.time()
            note({True: "防睡眠已开启（屏幕可照常关闭）", False: "防睡眠请求失败，系统可能照常睡眠",
                  None: "非 Windows，跳过防睡眠"}[awake_state])
        try:
            return _loop()
        finally:
            if awake and awake_state:
                keep_awake(False)
                note("防睡眠已撤销")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--slots", type=int, default=6, choices=range(1, 9),
                        help="主回测器槽位（账号共 8 槽；用 7、8 时 WorkBuddy 会被挤掉，平台 429 时主脚本自动降并发）")
    parser.add_argument("--no-keep-awake", action="store_true", help="不阻止系统睡眠")
    parser.add_argument("--name", default=None,
                        help="守第二个计划（例如 asi_pp）；不给就守 USA 主线（文件里的 RUN）")
    parser.add_argument("--daily-cap", type=int, default=None, help="传给主脚本的每日付费上限")
    parser.add_argument("--daily-hook", default=None,
                        help="每个配额日（北京时间 13:00 分界）跑一次的脚本，相对项目根目录，例如 tools/port_to_asi.py")
    parser.add_argument("--check", action="store_true",
                        help="只读自检：打印当前主脚本的身份和卡死判定，不结束任何进程、不启动守护")
    parser.add_argument("--secondary", action="store_true", help="Use a separate worker lock")
    parser.add_argument("--sc-mode", default="local", choices=("auto", "local", "shadow", "platform"))
    parser.add_argument("--batch", type=int, default=6, choices=range(1, 9))
    args = parser.parse_args()
    if args.name and args.name != RUN_NAME:
        use_plan(args.name)
    if args.daily_cap:
        EXTRA_ARGS[:] = ["--daily-cap", str(args.daily_cap)]
    EXTRA_ARGS.extend(["--sc-mode", args.sc_mode, "--batch", str(args.batch)])
    if args.secondary:
        EXTRA_ARGS.append("--secondary")
    if args.daily_hook:
        global DAILY_HOOK  # noqa: PLW0603
        DAILY_HOOK = args.daily_hook.replace("\\", "/")
    if args.check:
        owner = existing_worker()
        if not owner:
            print("没有在跑的主脚本")
            return 0
        info = process_info(owner["pid"])
        now = time.time()
        print(f"主脚本 PID {owner['pid']}（{owner['lock']}），心跳 {now - owner['ts']:.0f} 秒前")
        if info:
            print(f"  可执行文件 {info['image']}")
            print(f"  创建于 {datetime.fromtimestamp(info['created']).isoformat(timespec='seconds') if info['created'] else '读不到'}"
                  f"，早于最后心跳：{bool(info['created'] and info['created'] < owner['ts'])}")
        print(f"  判定：{stuck_verdict(owner, now, info, [])}")
        print(f"  假设心跳已 {KILL_AFTER // 60 + 1} 分钟未更新时的判定："
              f"{stuck_verdict({**owner, 'ts': now - KILL_AFTER - 60}, now, info, [])[0]}")
        return 0
    RUN.mkdir(parents=True, exist_ok=True)
    guard = wave.EngineLock(RUNS / GUARD_LOCK)
    owner = lock_owner(guard.path)
    if owner.get("pid") and wave.EngineLock._pid_alive(owner["pid"]):
        raise SystemExit("Smart Machine watchdog already running")
    error = guard.acquire()
    if error:
        raise SystemExit(error)
    try:
        return monitor(args.slots, guard, awake=not args.no_keep_awake)
    finally:
        guard.release()


if __name__ == "__main__":
    raise SystemExit(main())
