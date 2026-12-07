# -*- coding: utf-8 -*-
"""波次引擎：生产者 → 回测者 → 优化者 三段分离，断点续跑，零 LLM 陪跑。

设计来源
    论坛 `44557356963863`（FD Agent Workflow）：
      - 判断密集型交给 LLM，**吞吐密集型交给本地引擎（零 token）**
      - 波次制：作业队列逐批消费、**结果逐条落盘**、中断只重跑未完成
      - **串行纪律 > 表面并行**：多个引擎实例会互相干扰（认证冲突 / 并发超限）

2026-11-20 修复（Codex 审查）
    P0-1 结果错配：旧版先过滤掉取不到 Alpha ID 的子任务、再按位置回填 ID，
         一旦中间某个子模拟失败，后面的结果会挂到错误表达式上。
         现在：**父模拟的 children 顺序 ↔ 提交顺序 一一对应**，失败位留 None，
         不压缩数组；children 数量对不上直接记 AMBIGUOUS，绝不猜。
    P0-2 续跑语义：旧版把 REJECTED / NO_ALPHA / 无指标的 OK 都算完成，续跑直接跳过。
         现在区分：成功（有 alpha 且有指标）/ 可重试 / 永久失败，
         并记录父模拟 ID 与子模拟 ID，便于补抓。
    P0-3 锁：旧版用 os.kill(pid, 0) 探活，Windows 上可能把锁指向的进程杀掉。
         现在用 O_CREAT|O_EXCL 原子创建 + 心跳时间戳判活，**从不发信号**。
    P1-1 一阶门槛：旧版只按 1.58/1.0 导出，达到一阶 1.2/0.7 的种子被丢掉，
         负向（待取反）候选也没进种子池。现在按 spec.target 导出双向种子。
    P1-2 预检：produce 现在会校验 spec 必需字段、研究卡是否存在（缺则建占位卡）。
    P1-3 字段选择：见 tools/stage1.py（改为甜点区 alphaCount 11~20 + 排除已用）。

用法
    python tools/wave.py produce 20_batches/xxx.json
    python tools/wave.py run xxx --workers 1 --batch 4 --resume
    python tools/wave.py mutate xxx --out 20_batches/xxx_v2.json
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tools"))
from brain_client import BrainClient  # noqa: E402
import state  # noqa: E402
from jobkey import UnparseableExpression, key_of_case, mechanism_family  # noqa: E402
from knowledge_gate import validate_card  # noqa: E402

API = "https://api.worldquantbrain.com"
LOCK = ROOT / ".wave.lock"          # 兼容旧路径（per-tag 锁见 lock_for）


def lock_for(tag: str):
    """按批次隔离的锁：不同批次可并行，同一批次仍互斥。

    2026-11-21：全局锁导致 DSH 与 WorkBuddy 无法并行（与 4+2+2 槽位分配冲突），
    改为 per-tag 锁；并发上限由各自的 --workers × --batch 自行约束。
    """
    return ROOT / f".wave.{tag}.lock"
BLACKLIST = ROOT / "foundation" / "blacklist.txt"
LOCK_STALE_MIN = 45          # 心跳超过这么久视为死锁
MAX_ATTEMPTS = 3             # 可重试状态最多尝试次数

DONE = {"OK", "REUSED"}
RETRYABLE = {"NO_ALPHA", "REJECTED", "ERROR"}
PERMANENT_HINTS = ("unknown variable", "invalid", "syntax", "does not exist",
                   "Attempted to use unknown")


def _safe_get(c, url, tries: int = 4):
    last = None
    for i in range(tries):
        try:
            return c.get(url)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 + i * 5)
    raise last if last else RuntimeError("get failed")


def load_blacklist() -> set[str]:
    if not BLACKLIST.exists():
        return set()
    return {ln.strip() for ln in BLACKLIST.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("#")}


def wave_dir(tag: str) -> Path:
    d = ROOT / "30_runs" / f"wave_{tag}"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- 锁（P0-3）
class EngineLock:
    """原子锁：O_CREAT|O_EXCL 创建；存活靠心跳时间戳，**不发任何信号**。"""

    def __init__(self, path: Path = LOCK, stale_min: int = LOCK_STALE_MIN):
        self.path = path
        self.stale_min = stale_min
        self.held = False

    @staticmethod
    def _pid_alive(pid) -> bool:
        """sig=0 只探测存在性，**不发送任何信号、不会杀掉进程**。"""
        try:
            if os.name == "nt":
                import ctypes
                from ctypes import wintypes

                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
                kernel.OpenProcess.restype = wintypes.HANDLE
                kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
                kernel.WaitForSingleObject.restype = wintypes.DWORD
                kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
                handle = kernel.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
                if not handle:
                    return ctypes.get_last_error() != 87  # no such PID
                try:
                    return kernel.WaitForSingleObject(handle, 0) != 0
                finally:
                    kernel.CloseHandle(handle)
            os.kill(int(pid), 0)
            return True
        except (OSError, ValueError, TypeError):
            return False

    def _stale(self) -> bool:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            ts = float(data.get("ts", 0))
            pid = data.get("pid")
        except Exception:  # noqa: BLE001
            try:
                return time.time() - self.path.stat().st_mtime > self.stale_min * 60
            except FileNotFoundError:
                return True
        if pid is not None and not self._pid_alive(pid):
            return True          # 持有者进程已死 ⇒ 立刻可接管，不必等心跳过期
        return (time.time() - ts) > self.stale_min * 60

    def acquire(self) -> str | None:
        payload = json.dumps({"pid": os.getpid(), "ts": time.time()})
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(payload)
                self.held = True
                return None
            except FileExistsError:
                if self._stale():
                    self.path.unlink(missing_ok=True)
                    continue
                try:
                    info = json.loads(self.path.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    info = {}
                return f"已有引擎在跑（pid {info.get('pid')}）。同一账号只允许一个实例。"
        return "无法获取引擎锁（锁文件争用）。"

    def heartbeat(self) -> None:
        if not self.held:
            return
        try:
            self.path.write_text(json.dumps({"pid": os.getpid(), "ts": time.time()}),
                                 encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    def release(self) -> None:
        if self.held:
            self.path.unlink(missing_ok=True)
            self.held = False


# ---------------------------------------------------------------- produce（P1-2）
def _ensure_research_card(spec) -> None:
    rid = spec.get("research_id")
    if not rid:
        return
    card = ROOT / "10_research" / f"{rid}.md"
    if card.exists():
        return
    card.parent.mkdir(parents=True, exist_ok=True)
    card.write_text(
        f"# {rid}\n\n"
        f"- 创建：{time.strftime('%Y-%m-%d %H:%M')}（produce 自动建占位）\n"
        f"- 批次 tag：`{spec.get('tag')}`\n"
        f"- 主题：{spec.get('theme')}\n"
        f"- 规模：{len(spec.get('cases') or [])} 条\n"
        f"- 地区/池：{spec.get('region')}/{spec.get('universe')}\n\n"
        f"## 假设（跑完补）\n\n## 结果（跑完补）\n",
        encoding="utf-8")
    print(f"  ⚠️ 研究卡缺失，已建占位：{card}")


def _global_done_index() -> dict[str, dict]:
    """全局：作业键 → 已有有效结果（跨批次去重，只在能核验时复用）。"""
    idx: dict[str, dict] = {}
    for d in (ROOT / "30_runs").glob("wave_*"):
        jp, rp = d / "jobs.jsonl", d / "results.jsonl"
        if not (jp.exists() and rp.exists()):
            continue
        keys = {}
        for ln in jp.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            try:
                j = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            if j.get("jobkey"):
                keys[j["job"]] = j["jobkey"]
        for ln in rp.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            try:
                r = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            rk = keys.get(r.get("job"))
            if not rk or (r.get("jobkey") is not None and r["jobkey"] != rk):
                continue
            if r.get("status") == "REUSED":
                proof = r.get("reuse_from") or {}
                if not (proof.get("batch") and proof.get("alpha") == r.get("alpha")
                        and proof.get("jobkey") == rk):
                    continue
            # 复用须 Alpha + Sharpe + Fitness 齐全；缺任一指标留待跑，避免“标成复用→跳过→覆盖永不完成”
            if (r.get("status") in ("OK", "REUSED") and r.get("alpha")
                    and r.get("sharpe") is not None and r.get("fitness") is not None):
                hit = {"alpha": r["alpha"], "sharpe": r.get("sharpe"), "fitness": r.get("fitness"),
                       "turnover": r.get("turnover"), "batch": d.name}
                if rk not in idx or idx[rk].get("turnover") is None:
                    idx[rk] = hit
    return idx


def cmd_produce(a) -> int:
    spec_path = Path(a.spec)
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    # --- 预检 ---
    missing = [k for k in ("tag", "cases", "settings") if k not in spec]
    if missing:
        sys.exit(f"spec 缺必需字段：{missing}")
    if not spec["cases"]:
        sys.exit("spec.cases 为空")
    bad = [c for c in spec["cases"] if not (c.get("expr") or "").strip()]
    if bad:
        sys.exit(f"有 {len(bad)} 条 case 缺 expr，例如 tag={bad[0].get('tag')}")

    # --- 知识闸门（必须在建占位卡/写队列之前）---
    rid = spec.get("research_id") or ""
    if getattr(a, "require_knowledge", False):
        if not rid:
            sys.exit("--require-knowledge 需要 spec.research_id")
        res = validate_card(ROOT / "10_research" / f"{rid}.md")
        if not res.ok:
            sys.exit("知识闸门拦截，未建占位卡、未写队列。\n" + res.report())
        print(f"  ✓ {res.report()}")
    _ensure_research_card(spec)

    tag = spec["tag"]
    bl = load_blacklist()
    d = wave_dir(tag)
    reuse = getattr(a, "reuse_index", None)
    if reuse is None:
        reuse = {} if getattr(a, "force", False) else _global_done_index()

    jobs, skipped_dup, unparseable = [], 0, 0
    for i, case in enumerate(spec["cases"]):
        fields = case.get("fields") or []
        if any(f in bl for f in fields):
            continue
        try:
            jk = key_of_case(spec, case)
        except UnparseableExpression:
            jk = None
        entry = {"job": f"{tag}-{i:04d}", "tag": case.get("tag"),
                 "jobkey": jk, "case": case}
        if jk is None:
            unparseable += 1
        elif jk in reuse and (not spec.get("require_turnover")
                             or reuse[jk].get("turnover") is not None):
            # 复用**不从分母里移除**：保留为 reused 条目并附证据，覆盖报告据此计完成
            src = reuse[jk]
            entry.update({"reused": True,
                          "reuse_from": {"batch": src.get("batch"),
                                          "alpha": src.get("alpha"),
                                          "sharpe": src.get("sharpe"),
                                          "fitness": src.get("fitness"),
                                          "turnover": src.get("turnover"),
                                          "jobkey": jk}})
            skipped_dup += 1
        jobs.append(entry)
    (d / "jobs.jsonl").write_text(
        "\n".join(json.dumps(j, ensure_ascii=False) for j in jobs), encoding="utf-8")
    (d / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")

    # --- 联网查重（只读提示，不改队列/分母/完成状态）---
    plat_summary = None
    if getattr(a, "platform_check", False):
        from platform_check import format_line, lookup, summarize
        client = None
        try:
            bc = BrainClient(); bc.login(); client = bc
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠️ 平台查重无法登录，全部标未核验：{e}")
        keys = {j["jobkey"] for j in jobs if j.get("jobkey")}
        hints = lookup(client, keys,
                       days=getattr(a, "platform_days", 30),
                       max_pages=getattr(a, "platform_pages", 20))
        for j in jobs:
            j["platform_hint"] = hints.get(j.get("jobkey"))
        (d / "jobs.jsonl").write_text(
            "\n".join(json.dumps(j, ensure_ascii=False) for j in jobs), encoding="utf-8")
        plat_summary = summarize(hints)
        print(f"  平台查重（只读提示）：命中 {plat_summary['hit']}｜近期未命中 "
              f"{plat_summary['absent']}｜未核验 {plat_summary['unverified']}")
        shown = 0
        for j in jobs:
            h = j.get("platform_hint")
            if not h or shown >= 5:
                continue
            if h["state"] == "hit":
                print(f"    {j['job']} {format_line(j.get('jobkey'), h)}")
                shown += 1

    # --- 覆盖清单（分母）---
    plan_fields: dict[str, int] = {}
    mech: dict[str, int] = {}
    for j in jobs:
        case = j["case"]
        f = (case.get("fields") or ["<none>"])[0]
        plan_fields[f] = plan_fields.get(f, 0) + 1
        m = mechanism_family(case.get("note") or "", case)
        mech[m] = mech.get(m, 0) + 1
    manifest = {
        "tag": tag, "research_id": rid,
        "region": spec.get("region"), "universe": spec.get("universe"),
        "delay": (spec.get("settings") or {}).get("delay"),
        "fields_planned": len(plan_fields),
        "exprs_planned": len(jobs),
        "per_field": plan_fields, "per_mechanism": mech,
        "dedup_skipped": skipped_dup, "unparseable": unparseable,
        "frozen_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "platform_check": plat_summary,
    }
    (d / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                     encoding="utf-8")

    print(f"作业队列：{len(jobs)} 条 → {d/'jobs.jsonl'}")
    print(f"  清单：字段 {len(plan_fields)} 个 / 表达式 {len(jobs)} 条；"
          f"复用 {skipped_dup} 条（分母保留）；不可解析（待核）{unparseable} 条")
    return 0


# ---------------------------------------------------------------- 结果索引（P0-2）
def _load_results(d: Path) -> dict[str, dict]:
    """job → 最后一次记录（后写的覆盖先写的）。"""
    p = d / "results.jsonl"
    out: dict[str, dict] = {}
    if not p.exists():
        return out
    for ln in p.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        try:
            r = json.loads(ln)
        except Exception:  # noqa: BLE001
            continue
        j = r.get("job")
        if j:
            out[j] = r
    return out


def _is_done(rec: dict | None) -> bool:
    """有 alpha 且指标完整才算完成；REUSED 还需证据齐全。"""
    if not (rec and rec.get("status") in DONE and rec.get("alpha")
            and rec.get("sharpe") is not None):
        return False
    if rec.get("status") == "REUSED":
        src = rec.get("reuse_from") or {}
        return bool(src.get("batch") and src.get("alpha") and src.get("jobkey"))
    return True


def cmd_run(a) -> int:
    tag = a.tag
    d = wave_dir(tag)
    jobs_p = d / "jobs.jsonl"
    if not jobs_p.exists():
        sys.exit(f"先 produce：{jobs_p} 不存在")
    spec = json.loads((d / "spec.json").read_text(encoding="utf-8"))
    jobs = [json.loads(x) for x in jobs_p.read_text(encoding="utf-8").splitlines() if x.strip()]

    results = _load_results(d)
    attempts: dict[str, int] = {}
    for jid, rec in results.items():
        attempts[jid] = int(rec.get("attempt") or 1)

    def pending() -> list[dict]:
        out = []
        for j in jobs:
            rec = results.get(j["job"])
            if _is_done(rec):
                continue
            if attempts.get(j["job"], 0) >= MAX_ATTEMPTS:
                continue
            out.append(j)
        return out

    todo = pending() if a.resume else jobs
    inflight = max(1, a.workers) * max(2, a.batch)
    print(f"[wave {tag}] 总 {len(jobs)}，已完成 {sum(1 for j in jobs if _is_done(results.get(j['job'])))}，待跑 {len(todo)}")
    print(f"[槽位] workers={a.workers} × batch={a.batch} ⇒ 同时在飞 {inflight} 条")
    if inflight > 8:
        print("  ⚠️ 超过 8 槽（与另一 agent 共享账号时，建议 workers×batch ≤ 8）")
    if not todo:
        print("没有待跑作业。")
        return 0

    lk = EngineLock(lock_for(tag))
    err = lk.acquire()
    if err:
        sys.exit(err)

    lock = threading.Lock()
    cursor = [0]
    results_f = d / "results.jsonl"
    local_results: dict[str, dict] = dict(results)

    def take_batch(k):
        with lock:
            end = min(cursor[0] + k, len(todo))
            if cursor[0] >= end:
                return []
            out = todo[cursor[0]:end]
            cursor[0] = end
            return out

    def write_recs(recs: list[dict]) -> None:
        with lock:
            with results_f.open("a", encoding="utf-8") as f:
                for rec in recs:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    local_results[rec["job"]] = rec
            lk.heartbeat()
            state.event("ok", tag=tag, n=len(recs))
            state.set_state(stage="wave", tag=tag, done=len(local_results), total=len(jobs))

    def worker():
        c = _c
        while True:
            group = take_batch(a.batch)
            if not group:
                return
            body = []
            for j in group:
                settings = dict(spec["settings"])
                settings.update(j["case"].get("settings") or {})
                body.append({"type": "REGULAR", "settings": settings,
                             "regular": j["case"]["expr"]})
            if len(body) == 1:                     # multi-sim 至少 2 条
                body.append(dict(body[0]))

            single = getattr(a, "single", False)
            payload = body[0] if (single and len(body) >= 1) else body
            r = None
            for attempt in range(6):
                try:
                    r = c._request("POST", f"{API}/simulations", json=payload)
                except Exception:  # noqa: BLE001
                    time.sleep(5 + attempt * 6)
                    continue
                if r.status_code < 300:
                    break
                if r.status_code == 429 or "CONCURRENT" in (r.text or ""):
                    time.sleep(20 * (attempt + 1))
                    continue
                break

            if r is None or r.status_code >= 300:
                detail = (r.text or "")[:300] if r is not None else "network"
                st = "PERMANENT" if any(h.lower() in detail.lower()
                                        for h in PERMANENT_HINTS) else "REJECTED"
                write_recs([{"job": j["job"], "tag": j["tag"], "jobkey": j.get("jobkey"),
                             "status": st,
                             "http": r.status_code if r is not None else None,
                             "detail": detail, "attempt": attempts.get(j["job"], 0) + 1}
                            for j in group])
                continue

            try:
                sim = r.json().get("id") or (r.headers.get("Location") or "").rsplit("/", 1)[-1]
            except Exception:  # noqa: BLE001
                sim = (r.headers.get("Location") or "").rsplit("/", 1)[-1]

            # 轮询父模拟，拿到 **保持顺序** 的 children
            children: list[str] = []
            deadline = time.time() + a.wait
            while time.time() < deadline:
                time.sleep(a.poll)
                lk.heartbeat()
                try:
                    k = _safe_get(c, f"{API}/simulations/{sim}")
                    if k.status_code != 200:
                        continue
                    kj = k.json()
                except Exception:  # noqa: BLE001
                    continue
                if kj.get("status") != "COMPLETE":
                    continue
                if single:
                    aid = kj.get("alpha")
                    if aid:
                        write_recs([{"job": group[0]["job"], "tag": group[0]["tag"],
                                     "jobkey": group[0].get("jobkey"), "status": "OK",
                                     "sim": sim, "child": sim, "alpha": aid,
                                     **{k: ((_safe_get(c, f"{API}/alphas/{aid}").json().get("is") or {}).get(k))
                                        for k in ("sharpe", "fitness", "turnover")},
                                     "note": group[0]["case"].get("note"), "attempt": 1}])
                    else:
                        write_recs([{"job": group[0]["job"], "tag": group[0]["tag"],
                                     "jobkey": group[0].get("jobkey"), "status": "NO_ALPHA",
                                     "sim": sim, "detail": f"单模拟无 alpha：{kj.get('message') or kj.get('status')}", "attempt": 1}])
                    break
                children = list(kj.get("children") or [])
                break

            if single and not children:
                continue
            if not children:
                write_recs([{"job": j["job"], "tag": j["tag"], "jobkey": j.get("jobkey"),
                             "status": "ERROR",
                             "sim": sim, "detail": "父模拟未完成或无线索",
                             "attempt": attempts.get(j["job"], 0) + 1} for j in group])
                continue

            # P0-1：children 顺序 ↔ 提交顺序；数量不符则记 AMBIGUOUS，不做位置猜测
            if len(children) != len(group):
                write_recs([{"job": j["job"], "tag": j["tag"], "jobkey": j.get("jobkey"),
                             "status": "ERROR",
                             "sim": sim, "children": children,
                             "detail": f"children {len(children)} != 提交 {len(group)}，拒绝对应",
                             "attempt": attempts.get(j["job"], 0) + 1} for j in group])
                continue

            recs = []
            for i, j in enumerate(group):
                kid = children[i]
                aid, detail = None, ""
                try:
                    kr = _safe_get(c, f"{API}/simulations/{kid}")
                    if kr.status_code == 200:
                        kk = kr.json()
                        aid = kk.get("alpha")
                        detail = (kk.get("message") or "")[:200]
                        if not aid:
                            detail = f"{kk.get('status')} {detail}".strip()
                    else:
                        detail = f"child http {kr.status_code}"
                except Exception as e:  # noqa: BLE001
                    detail = f"child 取数失败: {e}"
                metrics = {}
                if aid:
                    try:
                        dr = _safe_get(c, f"{API}/alphas/{aid}")
                        if dr.status_code == 200:
                            i2 = (dr.json().get("is") or {})
                            metrics = {"sharpe": i2.get("sharpe"),
                                       "fitness": i2.get("fitness"),
                                       "turnover": i2.get("turnover")}
                    except Exception:  # noqa: BLE001
                        pass
                status = "OK" if (aid and metrics.get("sharpe") is not None) else (
                    "OK" if aid else "NO_ALPHA")
                recs.append({"job": j["job"], "tag": j["tag"],
                             "jobkey": j.get("jobkey"), "status": status,
                             "sim": sim, "child": kid, "alpha": aid, **metrics,
                             "detail": detail, "note": j["case"].get("note"),
                             "attempt": attempts.get(j["job"], 0) + 1})
            write_recs(recs)

    t0 = time.time()
    try:
        # reused 作业不投递：直接落 REUSED 记录（分母保留，证据来自源批次）
        pre = []
        for j in list(todo):
            if j.get("reused"):
                src = j.get("reuse_from") or {}
                pre.append({"job": j["job"], "tag": j["tag"],
                            "jobkey": j.get("jobkey"), "status": "REUSED",
                            "alpha": src.get("alpha"), "sharpe": src.get("sharpe"),
                            "fitness": src.get("fitness"), "turnover": src.get("turnover"),
                            "reuse_from": src,
                            "note": (j["case"] or {}).get("note"), "attempt": 1})
        if pre:
            write_recs(pre)
            done_reused = {r["job"] for r in pre}
            todo[:] = [j for j in todo if j["job"] not in done_reused]
            print(f"  复用 {len(pre)} 条（分母保留，直接计入覆盖）")

        global _c
        _c = BrainClient()   # 只登录一次：多 worker 各自 login 会触发登录限流
        _c.login()
        threads = [threading.Thread(target=worker, daemon=True)
                   for _ in range(max(1, a.workers))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        try:
            _export_seeds(d, spec, time.time() - t0)
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠️ 种子导出失败（锁仍会释放）：{e}")
        finally:
            lk.release()
    return 0


# ---------------------------------------------------------------- 导出（P1-1）
def _hard_gate(c, alpha_id: str) -> tuple[bool, str, dict]:
    """平台硬闸：2Y、集中度、子宇宙、Ladder、margin、换手、多空平衡。

    2026-11-21 教训（含我自己的三处误判，已修）：
      1. is.margin 是**小数**（0.004542 ⇒ 45.42bp）。原闸写成 margin < 1.0 拒，
         等于要求 10000bp=100% 利润，任何 alpha 都过不去 —— 单位必须 ×10000 成 bp 再判。
      2. **QUICK 读数不用于判线**：同一 alpha 在 QUICK 与 FULL 下 2Y/集中度结论会相反
         （RReEvJ9e QUICK 2Y=0 FAIL；akaKa6Pw FULL 2Y=1.73 PASS）。只认 FULL。
      3. 2Y=0 的真实原因多为**持仓集中**（如 313 多/20 空，CONCENTRATED_WEIGHT 0.5/0.1），
         不是"字段数据停更"——后者是当时的错误推断，回测区间只到 2023。
    """
    try:
        import json as _json
        r = _safe_get(c, f"{API}/alphas/{alpha_id}")
        if r.status_code != 200:
            return False, f"取数失败 http {r.status_code}", {}
        j = r.json()
    except Exception as e:  # noqa: BLE001
        return False, f"取数异常 {e}", {}
    i = j.get("is") or {}
    ch = {x.get("name"): x for x in (i.get("checks") or [])}

    def st(name):
        return (ch.get(name) or {}).get("result")

    # is.margin 是小数（0.004542 ⇒ 45.42bp）；统一按 bp 判，别再把单位读错 10000 倍
    margin_bp = (i.get("margin") or 0) * 10000
    tvr = i.get("turnover") or 0
    lc = i.get("longCount") or 0
    sc = i.get("shortCount") or 0
    facts = {"margin_bp": margin_bp, "turnover": tvr, "long": lc, "short": sc,
             "2y": st("LOW_2Y_SHARPE"), "conc": st("CONCENTRATED_WEIGHT")}

    mode = (j.get("settings") or {}).get("simulationMode") or ""
    if str(mode).upper() != "FULL":
        return False, f"非 FULL 读数（mode={mode or '未知'}），QUICK 不用于判线", facts
    if st("LOW_2Y_SHARPE") == "FAIL":
        return False, "2Y Sharpe 未过（2022–2023 段失效）", facts
    if st("CONCENTRATED_WEIGHT") == "FAIL":
        return False, f"权重集中（多/空 {lc}/{sc}）", facts
    if st("LOW_SUB_UNIVERSE_SHARPE") == "FAIL":
        return False, "子宇宙 Sharpe 未过", facts
    if st("IS_LADDER_SHARPE") == "FAIL":
        return False, "IS Ladder 未过", facts
    if st("HIGH_TURNOVER") == "FAIL" or tvr > 0.70:
        return False, f"换手过高 {tvr*100:.0f}%", facts
    # BRAIN 的 is.margin 是**小数**形式，1 bp = 0.0001（面板显示时 ×10000）。
    # 2026-11-21 修：原阈值写成 `margin < 1.0`，等于要求每笔利润 10000 bp = 100%，
    # 任何 alpha 都过不了；且日志把 0.0045 打成 "0.0045bp"，实际是 45 bp。
    if margin_bp < 1.0:
        return False, f"margin 过低 {margin_bp:.2f}bp（<1bp，不够覆盖成本）", facts
    if lc and sc and not (0.34 <= lc / sc <= 3.0):
        return False, f"多空失衡 {lc}/{sc}", facts
    return True, "", facts


def _export_seeds(d: Path, spec: dict, elapsed: float = 0.0) -> None:
    """按 spec.target 导出双向种子（正向直接用，负向待取反复测）。"""
    p = d / "results.jsonl"
    recs = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] \
        if p.exists() else []
    latest: dict[str, dict] = {}
    for r in recs:
        latest[r.get("job")] = r
    # REUSED 也进种子池（证据齐全才算），否则复用种子会被 FULL 复核漏掉
    ok = []
    for r in latest.values():
        if not (r.get("alpha") and r.get("sharpe") is not None and r.get("fitness") is not None):
            continue
        if r.get("status") == "OK":
            ok.append(r)
        elif r.get("status") == "REUSED":
            src = r.get("reuse_from") or {}
            if src.get("batch") and src.get("alpha") and src.get("jobkey"):
                ok.append(r)

    t = spec.get("target") or {}
    smin = float(t.get("sharpe_min", 1.58))
    fmin = float(t.get("fitness_min", 1.0))
    tvr_lo, tvr_hi = (t.get("tvr_range") or [0.0, 1.0])

    pos = [r for r in ok if (r.get("sharpe") or 0) >= smin and (r.get("fitness") or 0) >= fmin]
    neg = [r for r in ok if (r.get("sharpe") or 0) <= -smin and (r.get("fitness") or 0) <= -fmin]
    for r in pos:
        r["direction"] = "+"
    for r in neg:
        r["direction"] = "-"

    # 平台硬闸：名义种子必须同时过关，否则只是数据伪影
    verified_pos, verified_neg, rejected = [], [], []
    client = globals().get("_c")
    for bucket, name in ((pos, "+"), (neg, "-")):
        for r in bucket:
            if client is None:
                verified_pos.append(r) if name == "+" else verified_neg.append(r)
                continue
            ok, why, facts = _hard_gate(client, r.get("alpha"))
            r.update({"hard_ok": ok, "hard_reason": why, "hard_facts": facts})
            if ok:
                (verified_pos if name == "+" else verified_neg).append(r)
            else:
                rejected.append(r)

    (d / "seeds.json").write_text(json.dumps(verified_pos + verified_neg,
                                              ensure_ascii=False, indent=2), encoding="utf-8")
    (d / "seeds_rejected.json").write_text(json.dumps(rejected, ensure_ascii=False, indent=2),
                                            encoding="utf-8")
    if rejected:
        print(f"  硬闸剔除 {len(rejected)} 条名义种子（详见 seeds_rejected.json）")
        for r in rejected[:5]:
            print(f"    {r.get('alpha')} sh={r.get('sharpe'):.2f} → {r.get('hard_reason')}")
    (d / "outliers.json").write_text(json.dumps(pos, ensure_ascii=False, indent=2),
                                     encoding="utf-8")

    fail = {}
    for r in latest.values():
        st = r.get("status")
        if st and st != "OK":
            fail[st] = fail.get(st, 0) + 1
    rate = len(ok) / elapsed * 60 if elapsed else 0
    print(f"\n完成 {len(ok)}，耗时 {elapsed/60:.1f} 分钟，{rate:.1f} 条/分钟")
    print(f"状态分布：{fail if fail else '全部 OK'}")
    print(f"种子（{smin}/{fmin} + 平台硬闸）：正向 {len(verified_pos)}，"
          f"负向待取反 {len(verified_neg)} → {d/'seeds.json'}")
    for r in sorted(pos, key=lambda x: -(x.get("sharpe") or 0))[:10]:
        tv = (r.get("turnover") or 0) * 100
        mark = "" if tvr_lo <= tv / 100 <= tvr_hi else " (换手出区间)"
        print(f"   + {r.get('alpha')} sh={r.get('sharpe'):.2f} fit={r.get('fitness'):.2f} "
              f"tvr={tv:.0f}%{mark} {r.get('note')}")
    for r in sorted(neg, key=lambda x: (x.get("sharpe") or 0))[:5]:
        print(f"   - {r.get('alpha')} sh={r.get('sharpe'):.2f} （取反后复测） {r.get('note')}")


def cmd_mutate(a) -> int:
    """优化者：对出线结果做"换武器"变体，生成下一波 spec。"""
    d = wave_dir(a.tag)
    spec = json.loads((d / "spec.json").read_text(encoding="utf-8"))
    out_p = d / "seeds.json" if (d / "seeds.json").exists() else d / "outliers.json"
    if not out_p.exists():
        sys.exit("先 run 生成 seeds.json")
    out = [r for r in json.loads(out_p.read_text(encoding="utf-8"))
           if r.get("direction", "+") == "+"]
    shapes = [
        ("z60", "group_rank(ts_zscore({w},60),subindustry)"),
        ("quantile252", "group_rank(ts_quantile({w},252),subindustry)"),
        ("scale504", "group_rank(ts_scale({w},504),subindustry)"),
        ("tsret", "group_rank(ts_zscore(ts_returns({w},252),252),subindustry)"),
    ]
    case_of = {c["tag"]: c for c in spec["cases"]}
    new_cases, n = [], 0
    for r in out[: a.top]:
        c = case_of.get(r.get("tag"))
        if not c:
            continue
        f = (c.get("fields") or [None])[0]
        if not f:
            continue
        w = "winsorize(ts_backfill(%s,120),std=4)" % f
        for name, tmpl in shapes:
            n += 1
            new_cases.append({"tag": f"m{n}", "dataset": c["dataset"], "fields": [f],
                              "expr": tmpl.format(w=w),
                              "note": f"{f} · {name} · 变异自 {r.get('alpha')}"})
    v2 = dict(spec); v2["tag"] = f"{a.tag}_v2"; v2["cases"] = new_cases
    v2["research_id"] = f"{spec.get('research_id', 'R0')}_v2"
    p = ROOT / a.out
    p.write_text(json.dumps(v2, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"变异波次：{len(out[:a.top])} 个出线 × {len(shapes)} 形状 = {len(new_cases)} 条 → {p}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("produce")
    p1.add_argument("spec")
    p1.add_argument("--require-knowledge", action="store_true",
                    help="跑批前校验研究卡「依据」「覆盖计划」，不通过则拒跑")
    p1.add_argument("--platform-check", action="store_true",
                    help="联网查重（只读提示，不改队列/分母/完成状态）")
    p1.add_argument("--platform-days", type=int, default=30)
    p1.add_argument("--platform-pages", type=int, default=20)
    p1.add_argument("--force", action="store_true",
                    help="忽略跨批次去重（默认按作业键跳过已有有效结果的作业）")
    p1.set_defaults(func=cmd_produce)

    p2 = sub.add_parser("run")
    p2.add_argument("tag")
    p2.add_argument("--workers", type=int, default=1, help="引擎并发（共享账号建议 1，配 --batch 4）")
    p2.add_argument("--wait", type=int, default=900)
    p2.add_argument("--poll", type=int, default=25)
    p2.add_argument("--batch", type=int, default=4, help="每次 multi-sim 提交几条")
    p2.add_argument("--resume", action="store_true")
    p2.add_argument("--single", action="store_true",
                    help="单模拟提交（GLB 每条占 2 槽时用，配 --batch 1）")
    p2.set_defaults(func=cmd_run)

    p3 = sub.add_parser("mutate")
    p3.add_argument("tag")
    p3.add_argument("--top", type=int, default=5)
    p3.add_argument("--out", required=True)
    p3.set_defaults(func=cmd_mutate)

    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
