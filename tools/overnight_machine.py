"""Keep the existing USA/D1 campaigns running in order on their shared slot budget."""
import argparse
import subprocess
import sys
import time

import machine_runner as runner
import wave


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slots", type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    runs = wave.ROOT / "30_runs"
    supervisor = wave.EngineLock(runs / ".overnight_machine.lock")
    error = supervisor.acquire()
    if error:
        raise SystemExit(error)
    print("守护已启动，有运行中的队列时等待原进程。", flush=True)
    try:
        for name in ("usa_d1_refine", "usa_d1_priority"):
            directory = runs / f"alpha_machine_{name}"
            plan = runner.read_json(directory / "plan.json")
            campaign_lock = wave.EngineLock(runs / ".alpha_machine.lock")
            while runner.read_json(directory / "progress.json", {}).get("index", 0) < len(plan["batches"]):
                supervisor.heartbeat()
                if campaign_lock.path.exists() and not campaign_lock._stale():
                    time.sleep(30)
                    continue
                receipts = (runner.read_json(path, {}) for path in runs.glob("wave_am_*/receipt.json"))
                if any(receipt.get("phase") == "sending" for receipt in receipts):
                    print("投递状态待核对，暂停重启。", flush=True)
                    time.sleep(60)
                    continue
                print(f"接续 {name}，最多 {args.slots} 槽", flush=True)
                command = [sys.executable, "-X", "utf8", "-u",
                           str(wave.ROOT / "tools" / "alpha_machine.py"),
                           "--name", name, "--run", "--slots", str(args.slots)]
                with subprocess.Popen(command, cwd=wave.ROOT) as process:
                    while process.poll() is None:
                        supervisor.heartbeat()
                        try:
                            process.wait(timeout=30)
                        except subprocess.TimeoutExpired:
                            pass
                if process.returncode:
                    print(f"{name} 退出码 {process.returncode}，60 秒后检查续跑条件。", flush=True)
                    time.sleep(60)
        print("USA/D1 两个计划均已完成。", flush=True)
    finally:
        supervisor.release()


if __name__ == "__main__":
    main()
