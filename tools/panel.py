# -*- coding: utf-8 -*-
"""brain-lab 本地回测面板：看运行状态、候选、回测结果、测过的字段，一键开关回测。

只监听 127.0.0.1，不连 BRAIN（「核验候选」任务除外，它调用 tools/read_candidates.py 只读核验）。
从不提交 Alpha。开关回测走 tools/smart_watchdog.py：
    启动 = 拉起守护（守护再拉起主脚本，槽位上限 6，已在跑就拒绝）
    暂停 / 继续 = 写 ai/directives.jsonl 的 pause / resume（在途照收，只停新投递）
    停止 = 核对是同一个 python 进程后，先结束守护、再结束主脚本（在途模拟在平台上照跑，下次启动对账收回）

用法（项目根目录）
    .\\py.cmd -u tools\\panel.py --open          # 或双击 启动面板.bat
    浏览器打开 http://127.0.0.1:8766
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import webbrowser
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "30_runs"
TOOLS = ROOT / "tools"
HTML = TOOLS / "panel.html"
WATCHDOG_LOCK = ".smart_watchdog.lock"
WORKER_LOCKS = (".smart_machine.lock", ".alpha_machine.lock", ".overnight_machine.lock")
START_ARGS = []            # 面板「启动回测」额外传给守护的参数（看第二个计划时用）
DEFAULT_SLOTS = 6
PLAN_LABEL = "USA 主线"
SEED = (1.2, 0.6)          # 一阶入围线
PASS = (1.58, 1.0)         # 提交线（只作展示筛选，阈值源仍是 foundation/gates.py）
ANOMALY = 5.0              # |Sharpe| 上限
ANOMALY_FIT = 4.0          # |Fitness| 上限（与 smart_policy 伪影规则一致）
def _active_name():
    """面板看的运行目录必须跟守护进程一致，否则状态永远显示旧计划。

    唯一真源是 smart_watchdog.RUN（换计划只改那一行）。这里推导失败才退回旧默认名。
    """
    try:
        import smart_watchdog  # noqa: PLC0415
        return smart_watchdog.RUN_NAME
    except Exception:  # noqa: BLE001
        return "usa_d1_smart"


NAME = _active_name()
TASKS = {
    "status": ("回测器进度", ["tools/smart_machine.py", "--status", "--name", NAME], 60),
    "pending": ("AI 待办：待写简报与近失种子", ["tools/smart_ai.py", "pending"], 60),
    "validate": ("校验简报与指令", ["tools/smart_ai.py", "validate"], 60),
    "review": ("生成每晚复盘草稿", ["tools/smart_ai.py", "review"], 120),
    "wd_check": ("守护自检（只读）", ["tools/smart_watchdog.py", "--check"], 60),
    "read_candidates": ("核验候选（连 BRAIN 只读）", ["tools/read_candidates.py"], 3600),
    "lc_validate_sc": ("本地 SC 与平台 SC 对比（约 10~40 分钟）", ["tools/local_corr.py", "validate-sc"], 3600),
    "lc_validate_pc": ("PC 本地估计验证（下载参照 PnL + 留一法）", ["tools/local_corr.py", "validate-pc", "--fetch"], 1800),
    "lc_build": ("更新已提交 alpha 的 PnL 缓存", ["tools/local_corr.py", "build"], 1800),
    "submitted_log": ("刷新已提交台账（连 BRAIN 只读）", ["tools/submitted_log.py"], 900),
}
DOCS = {
    "state": "STATE.md 第 0 节", "candidates": "候选清单 candidates.md", "review": "最新每晚复盘",
    "checks": "最新候选核验结果", "ai_loop": "AI 判断层协议", "alert": "ALERT.txt",
    "sc_valid": "最新本地 SC 对比", "pc_valid": "最新 PC 估计验证",
    "watchdog_log": "守护日志（尾部）", "worker_log": "主脚本日志（尾部）", "collab": "COLLAB.md 最近记录",
}


# ── 读文件（按 mtime 缓存）──────────────────────────────────────────────
_FILE_CACHE: dict = {}
_FILE_LOCK = threading.Lock()


def _stamp(path):
    try:
        st = path.stat()
        return st.st_mtime, st.st_size
    except OSError:
        return None


def _cached_parse(path, parser):
    path = Path(path)
    stamp = _stamp(path)
    if stamp is None:
        return None
    key = (str(path), parser.__name__)
    with _FILE_LOCK:
        hit = _FILE_CACHE.get(key)
        if hit and hit[0] == stamp:
            return hit[1]
    try:
        value = parser(path)
    except (OSError, ValueError):
        value = None
    with _FILE_LOCK:
        _FILE_CACHE[key] = (stamp, value)
    return value


def _parse_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _parse_jsonl(path):
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def read_json(path, default=None):
    value = _cached_parse(path, _parse_json)
    return default if value is None else value


def read_jsonl(path):
    return _cached_parse(path, _parse_jsonl) or []


def tail_text(path, size=8000):
    path = Path(path)
    if not path.exists():
        return ""
    with path.open("rb") as f:
        f.seek(0, 2)
        end = f.tell()
        f.seek(max(0, end - size))
        data = f.read()
    text = data.decode("utf-8", errors="replace")
    return text if end <= size else text[text.find("\n") + 1:]


def tail_jsonl(path, size=400_000):
    out = []
    for line in tail_text(path, size).splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def num(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if value == value and abs(value) != float("inf") else None


def epoch(value, fallback=None):
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    return fallback


class TTL:
    def __init__(self):
        self.data, self.lock = {}, threading.Lock()

    def get(self, key, ttl, fn):
        now = time.time()
        with self.lock:
            hit = self.data.get(key)
            if hit and now - hit[0] < ttl:
                return hit[1]
        value = fn()
        with self.lock:
            self.data[key] = (now, value)
        return value


CACHE = TTL()


# ── 进程（复用 smart_watchdog 的身份核对；导入失败时只按心跳判断）────────────
def _watchdog_module():
    try:
        import smart_watchdog  # noqa: PLC0415
        return smart_watchdog
    except Exception:  # noqa: BLE001
        return None


def lock_owner(name):
    return read_json(RUNS / name, {}) if (RUNS / name).exists() else {}


def proc_info(pid):
    wd = _watchdog_module()
    if not wd or not pid:
        return None
    try:
        return wd.process_info(pid)
    except Exception:  # noqa: BLE001
        return None


def alive(owner, stale=180):
    if not owner.get("pid"):
        return False
    info = proc_info(owner["pid"])
    if info is not None:
        return bool(info.get("alive")) and not (info.get("created") and owner.get("ts")
                                                 and info["created"] > float(owner["ts"]) + 1)
    return time.time() - float(owner.get("ts") or 0) < stale


def verified(owner):
    """可以安全结束：活着、是 python、创建早于最后心跳（不是被复用的 PID）。"""
    info = proc_info(owner.get("pid"))
    if not info or not info.get("alive"):
        return False, "进程不在或读不到身份"
    if not info.get("image") or "python" not in os.path.basename(info["image"]).lower():
        return False, f"PID {owner['pid']} 不是 python（{info.get('image')}）"
    if info.get("created") and owner.get("ts") and info["created"] > float(owner["ts"]) + 1:
        return False, f"PID {owner['pid']} 已被系统复用"
    return True, ""


# ── 回测结果汇总 ────────────────────────────────────────────────────────
RUNNERS = {"main": "主回测器", "manual": "WorkBuddy/手动", "early": "早期批次", "old_am": "旧 Alpha Machine",
           "ledger": "台账"}


def runner_of(src):
    """谁跑的：按来源目录判断。wave_sm_* 是 6 槽主回测器；20_batches 批次是 WorkBuddy 或手动定向实验。"""
    src = src or ""
    if src.startswith("wave_sm_"):
        return "main"
    if src.startswith("wave_am_"):
        return "old_am"
    if src.startswith("wave_"):
        return "early"
    if src in ("traversed_index", "已遍历台账"):
        return "ledger"
    return "manual"


def _row(region, universe, dataset, field, expr, mech, status, alpha, sh, fit, tvr, src, ts, stage=None, mode=None):
    return {"region": region or "USA", "universe": universe, "dataset": dataset, "field": field,
            "expr": expr, "mech": mech, "status": status, "alpha": alpha, "sh": num(sh), "fit": num(fit),
            "tvr": num(tvr), "src": src, "ts": ts, "stage": stage,
            "mode": (mode or "").upper() or None,   # QUICK = 一阶快速回测，只有基本指标；FULL 才有提交检查
            "runner": runner_of(src)}


def wave_rows():
    rows = []
    for d in sorted(RUNS.glob("wave_*")):
        jp, rp = d / "jobs.jsonl", d / "results.jsonl"
        if not (jp.exists() and rp.exists()):
            continue
        spec = read_json(d / "spec.json", {}) or {}
        base = spec.get("settings") or {}
        mtime = _stamp(rp)[0]
        jobs = {j.get("job"): j for j in read_jsonl(jp)}
        latest = {}
        for r in read_jsonl(rp):
            latest[r.get("job")] = r
        for jid, r in latest.items():
            job = jobs.get(jid) or {}
            case = job.get("case") or {}
            fields = case.get("fields") or []
            if not fields:
                continue
            st = job.get("settings") or {**base, **(case.get("settings") or {})}
            rows.append(_row(st.get("region") or spec.get("region"), st.get("universe") or spec.get("universe"),
                             case.get("dataset"), fields[0], case.get("expr"),
                             case.get("mechanism") or case.get("probe"), r.get("status"), r.get("alpha"),
                             r.get("sharpe"), r.get("fitness"), r.get("turnover"), d.name,
                             epoch(r.get("ts"), mtime), job.get("stage"), st.get("simulationMode")))
    return rows


_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def field_names():
    """{region: {field: dataset}}，用来从表达式里认字段。"""
    def build():
        meta, _ = field_meta()
        out = defaultdict(dict)
        for region, ds, field in meta:
            out[region].setdefault(field, ds)
        return out
    return CACHE.get("names", 3600, build)


def fields_in(expr, region):
    names = field_names().get(region or "USA", {})
    seen = []
    for tok in _TOKEN.findall(expr or ""):
        if tok in names and tok not in seen:
            seen.append(tok)
    return seen, [names[t] for t in seen]


def legacy_rows():
    """20_batches/<tag>.json + 30_runs/<tag>/{alpha_ids,results}.json（WorkBuddy 的 run_pool 批次）。"""
    rows = []
    for sp in sorted((ROOT / "20_batches").glob("*.json")):
        d = RUNS / sp.stem
        ids_p, res_p = d / "alpha_ids.json", d / "results.json"
        if not (ids_p.exists() and res_p.exists()):
            continue
        spec = read_json(sp, {}) or {}
        cases = spec.get("cases") or []
        ids = read_json(ids_p, []) or []
        if not cases or len(ids) != len(cases):
            continue
        raw = read_json(res_p, []) or []
        if isinstance(raw, dict):
            raw = raw.get("results", [])
        by = {(x.get("alpha") or x.get("alpha_id")): x for x in raw if isinstance(x, dict)}
        st = spec.get("settings") or {}
        mtime = _stamp(res_p)[0]
        for case, aid in zip(cases, ids):
            x = by.get(aid)
            if not x or not case.get("expr"):
                continue
            cst = {**st, **(case.get("settings") or {})}
            region = cst.get("region") or spec.get("region") or "USA"
            fields = case.get("fields")
            datasets = [case.get("dataset")] * len(fields or [])
            if not fields:
                fields, datasets = fields_in(case["expr"], region)
            if not fields:
                continue
            combo = len(fields) > 1
            row = _row(region, cst.get("universe"), case.get("dataset") or datasets[0],
                       " + ".join(fields) if combo else fields[0], case.get("expr"), case.get("tag"), "OK", aid,
                       x.get("sharpe"), x.get("fitness"), x.get("turnover", x.get("tvr")), sp.stem, mtime,
                       mode=cst.get("simulationMode"))
            row["combo"] = combo
            if combo:
                row["dataset"] = " + ".join(dict.fromkeys(d for d in datasets if d))
            rows.append(row)
    return rows


def blacklist():
    p = ROOT / "foundation" / "blacklist.txt"
    if not p.exists():
        return set()
    return {l.strip() for l in p.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")}


MODEL_LIKE = re.compile(r"(model|(^|_)dl(_|$)|cnn|chart|pred|neural|deep|(^|_)ml(_|$))", re.I)  # 同 smart_policy


def model_like(dataset, category=None):
    return bool(MODEL_LIKE.search(dataset or "")) or category == "model"


def artifact(r):
    return (r["sh"] is not None and abs(r["sh"]) > ANOMALY) or (r["fit"] is not None and abs(r["fit"]) > ANOMALY_FIT)


def all_rows():
    return CACHE.get("rows", 60, lambda: wave_rows() + legacy_rows())


def pc_map():
    def build():
        out = {}
        for path in list(ROOT.glob("_pc*.log")) + list(RUNS.glob("*pc*.log")):
            for line in tail_text(path, 2_000_000).splitlines():
                m = re.match(r"^(\w{8})\s+(?:[\d.-]+|--)\s+([\d.]+)\s", line)
                if m:
                    out[m.group(1)] = float(m.group(2))
        for d in RUNS.glob("smart_*"):
            for c in read_jsonl(d / "checks.jsonl"):
                if c.get("kind") == "pc" and num(c.get("value")) is not None:
                    out[c["alpha"]] = num(c["value"])
        # 🔴 2026-11-28：人工回填优先（最后覆盖 ⇒ 优先级最高）。
        # 用户实践：PC 极难自动读，只有点 check / 提交且其他检查全过时才给值。
        # 他把值贴进面板，就当作权威读数 —— 比任何自动抓的都可信。
        for row in read_jsonl(RUNS / "_pc_manual.jsonl"):
            aid, val = row.get("alpha"), num(row.get("pc"))
            if aid and val is not None:
                out[aid] = val
        return out
    return CACHE.get("pc", 60, build)


def field_meta():
    def build():
        db = ROOT / "foundation" / "field_meta.sqlite"
        out, counts = {}, Counter()
        if not db.exists():
            return out, counts
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
            for region, ds, field, ftype, cat, alphas, users, desc in con.execute(
                    "SELECT region, dataset, field, type, category, alphas, users, description FROM field_meta "
                    "WHERE type IN ('MATRIX','VECTOR')"):
                out[(region, ds, field)] = (ftype, cat, alphas, users, (desc or "")[:160])
                counts[(region, ds)] += 1
        return out, counts
    return CACHE.get("meta", 3600, build)


def smart_verdicts():
    out = {}
    for d in RUNS.glob("smart_*"):
        for f in read_jsonl(d / "families.jsonl"):
            out[(f.get("dataset"), f.get("field"))] = f.get("verdict")
    return out


def field_index(runner=""):
    def build():
        rows = [r for r in all_rows() if not runner or r["runner"] == runner]
        idx = {}
        for r in rows:
            if not r["dataset"] or not r["field"] or r.get("combo"):
                continue
            key = (r["region"], r["dataset"], r["field"])
            e = idx.setdefault(key, {"region": key[0], "dataset": key[1], "field": key[2], "n": 0, "valid": 0,
                                     "seeds": 0, "passed": 0, "best": None, "last": 0, "srcs": set(),
                                     "artifacts": 0, "full_n": 0, "best_full": None, "runners": Counter()})
            e["n"] += 1
            e["runners"][r["runner"]] += 1
            e["srcs"].add(r["src"])
            e["last"] = max(e["last"], r["ts"] or 0)
            if r["sh"] is None or r["fit"] is None:
                continue
            e["valid"] += 1
            sh, fit = r["sh"], r["fit"]
            if artifact(r):
                e["artifacts"] = e.get("artifacts", 0) + 1
                continue
            if (sh >= SEED[0] and fit >= SEED[1]) or (sh <= -SEED[0] and fit <= -SEED[1]):
                e["seeds"] += 1
            if sh >= PASS[0] and fit >= PASS[1]:
                e["passed"] += 1
            pick = {k: r[k] for k in ("sh", "fit", "tvr", "alpha", "expr", "src", "mech", "mode", "runner")}
            if e["best"] is None or abs(sh) > abs(e["best"]["sh"]):
                e["best"] = pick
            if r["mode"] == "FULL":
                e["full_n"] += 1
                if e["best_full"] is None or abs(sh) > abs(e["best_full"]["sh"]):
                    e["best_full"] = pick
        tsv = ROOT / "foundation" / "traversed_index.tsv"
        if tsv.exists() and runner in ("", "ledger"):
            lines = tail_text(tsv, 50_000_000).splitlines()
            for line in lines[1:]:
                p = line.split("\t")
                if len(p) < 10:
                    continue
                key = (p[1] or "USA", p[4], p[5])
                if key in idx or not p[4] or not p[5]:
                    continue
                best = num(p[8])
                idx[key] = {"region": key[0], "dataset": p[4], "field": p[5], "n": int(num(p[6]) or 0),
                            "valid": int(num(p[7]) or 0), "seeds": None, "passed": None,
                            "best": {"sh": best, "fit": None, "tvr": None, "alpha": None, "expr": None,
                                     "src": "已遍历台账", "mech": None, "mode": None, "runner": "ledger"} if best is not None else None,
                            "last": 0, "srcs": {"traversed_index"}, "full_n": None, "best_full": None,
                            "runners": Counter({"ledger": 1})}
        meta, _ = field_meta()
        black = blacklist()
        verdicts = smart_verdicts()
        pcs = pc_map()
        out = []
        for key, e in idx.items():
            m = meta.get(key)
            b, bf = e["best"], e["best_full"]
            out.append({**{k: v for k, v in e.items() if k not in ("srcs", "best", "best_full", "runners")},
                        "best_mode": b and b["mode"], "best_runner": b and b["runner"],
                        "full_runner": bf and bf["runner"], "runners": dict(e["runners"]),
                        "full_alpha": bf and bf["alpha"], "full_sh": bf and bf["sh"], "full_fit": bf and bf["fit"],
                        "full_tvr": bf and bf["tvr"], "full_pc": pcs.get(bf["alpha"]) if bf and bf["alpha"] else None,
                        "sources": len(e["srcs"]), "src": ", ".join(sorted(e["srcs"]))[:120],
                        "best_sh": b and b["sh"], "best_fit": b and b["fit"], "best_tvr": b and b["tvr"],
                        "best_alpha": b and b["alpha"], "best_expr": b and b["expr"], "best_mech": b and b["mech"],
                        "pc": pcs.get(b["alpha"]) if b and b["alpha"] else None,
                        "verdict": verdicts.get((key[1], key[2])), "blacklisted": key[2] in black,
                        "model_like": model_like(key[1], m and m[1]),
                        "type": m and m[0], "category": m and m[1], "alphas": m and m[2], "users": m and m[3],
                        "desc": m and m[4]})
        out.sort(key=lambda x: -abs(x["best_sh"] or 0))
        return out
    return CACHE.get(f"fields:{runner}", 60, build)


# ── API ─────────────────────────────────────────────────────────────────
def run_dir(name=None):
    name = name or NAME
    return RUNS / f"smart_{name}"


def api_status(name=None):
    name = name or NAME
    rd = run_dir(name)
    now = time.time()
    wd = lock_owner(WATCHDOG_LOCK)
    wd_alive = alive(wd, stale=60)
    worker, worker_lock = {}, None
    for lock in WORKER_LOCKS:
        o = lock_owner(lock)
        if o.get("pid") and alive(o):
            worker, worker_lock = o, lock
            break
    progress = read_json(rd / "progress.json", {}) or {}
    state = read_json(rd / "state.json", {}) or {}
    ai = state.get("ai") or {}
    hb_age = round(now - float(worker["ts"])) if worker.get("ts") else None
    last = epoch(progress.get("last_progress"))
    receipt_age = round(now - last) if last else None
    if worker and hb_age is not None and hb_age > 600:
        mode = "stuck"
    elif worker:
        mode = "paused" if ai.get("paused") else "running"
    else:
        mode = "starting" if wd_alive else "stopped"
    # 48 小时吞吐
    since = now - 48 * 3600
    hours = Counter()
    for r in read_jsonl(RUNS / f"wave_sm_{name}" / "results.jsonl"):
        t = epoch(r.get("ts"))
        if t and t >= since and r.get("status") == "OK":
            hours[int(t // 3600)] += 1
    events = [e for e in tail_jsonl(RUNS / "_events.jsonl")
              if e.get("tag") == f"sm_{name}" or str(e.get("kind", "")).startswith(("watchdog", "panel"))]
    gaps = [{"end": epoch(e["ts"]), "minutes": e.get("minutes")} for e in events
            if e.get("kind") == "watchdog_gap" and (epoch(e["ts"]) or 0) >= since]
    applied = read_jsonl(rd / "ai" / "applied.jsonl")[-5:]
    alert = tail_text(rd / "ALERT.txt", 2000)
    return {
        "now": now, "name": name, "mode": mode,
        "watchdog": {"pid": wd.get("pid"), "alive": wd_alive,
                     "heartbeat": read_json(rd / "watchdog_heartbeat.json", {})},
        "worker": {"pid": worker.get("pid"), "lock": worker_lock, "heartbeat_age": hb_age},
        "progress": progress, "receipt_age": receipt_age,
        "paused": bool(ai.get("paused")), "slot_cap": ai.get("slot_cap"),
        "hourly": [{"t": h * 3600, "n": hours.get(h, 0)} for h in range(int(since // 3600) + 1, int(now // 3600) + 1)],
        "gaps": gaps,
        "events": [{k: e.get(k) for k in ("ts", "kind", "field", "verdict", "reason", "detail", "minutes",
                                         "stage", "dataset", "op", "ok", "error", "pid")}
                   for e in events[-60:]][::-1],
        "applied": applied[::-1], "alert": alert,
        "stages": progress.get("stages") or {}, "verdicts": progress.get("verdicts") or {},
    }


def api_results(name=None, limit=800):
    name = name or NAME
    w = RUNS / f"wave_sm_{name}"
    jobs = {j.get("job"): j for j in read_jsonl(w / "jobs.jsonl")}
    latest = {}
    for r in read_jsonl(w / "results.jsonl"):
        latest[r.get("job")] = r
    rows = []
    for jid, r in latest.items():
        j = jobs.get(jid) or {}
        c = j.get("case") or {}
        st = j.get("settings") or {}
        rows.append({"ts": epoch(r.get("ts")), "job": jid, "family": j.get("family"), "stage": j.get("stage"),
                     "mech": c.get("mechanism"), "dataset": c.get("dataset"),
                     "field": (c.get("fields") or [None])[0], "status": r.get("status"), "alpha": r.get("alpha"),
                     "sh": num(r.get("sharpe")), "fit": num(r.get("fitness")), "tvr": num(r.get("turnover")),
                     "margin": num(r.get("margin_bp")), "mode": (st.get("simulationMode") or "").upper() or None,
                     "neut": st.get("neutralization"), "decay": st.get("decay"),
                     "expr": c.get("expr"), "detail": r.get("detail")})
    rows.sort(key=lambda x: -(x["ts"] or 0))
    return {"rows": rows[:limit], "total": len(rows)}


def api_submitted(since="", region="", q="", u26="", limit=400):
    """已提交台账：表达式 / 字段 / 指标 / U26 达标。

    数据源 30_runs/submitted_log.jsonl，由 tools/submitted_log.py 拉平台生成。
    这里是纯读 + 过滤，不联网，所以刷新页面不会打平台。
    """
    rows = read_jsonl(RUNS / "submitted_log.jsonl")
    meta = read_json(RUNS / "submitted_log.meta.json", {}) or {}
    # PC/SC 快照：平台提交后不再在 UI 显示，由 tools/pc_snapshot.py 落本地
    pc_map = read_json(RUNS / "submitted_pc.json", {}) or {}
    rows = [{**r, "pc": (pc_map.get(r.get("alpha")) or {}).get("pc"),
             "sc": (pc_map.get(r.get("alpha")) or {}).get("sc")} for r in rows]
    ql = (q or "").lower().strip()
    out = []
    for r in rows:
        if since and (r.get("submitted") or "") < since:
            continue
        if region and r.get("region") != region:
            continue
        if u26 == "1" and not r.get("u26"):
            continue
        if ql:
            hay = " ".join([r.get("alpha") or "", r.get("expr") or "",
                            " ".join(r.get("fields") or []), " ".join(r.get("datasets") or []),
                            r.get("region") or ""]).lower()
            if ql not in hay:
                continue
        out.append(r)
    # 汇总：全部（不受筛选影响）用于看总账，筛选后用于看当前视图
    def roll(xs):
        n = len(xs)
        return {
            "n": n,
            "u26": sum(1 for x in xs if x.get("u26")),
            "atom": sum(1 for x in xs if x.get("atom")),
            "sh2": sum(1 for x in xs if (x.get("sharpe") or 0) >= 2),
            "fit2": sum(1 for x in xs if (x.get("fitness") or 0) >= 2),
            "tvr": sum(1 for x in xs if x.get("turnover") is not None and 0.15 <= x["turnover"] <= 0.30),
            "sh_avg": round(sum((x.get("sharpe") or 0) for x in xs) / n, 3) if n else None,
            "fit_avg": round(sum((x.get("fitness") or 0) for x in xs) / n, 3) if n else None,
        }
    return {"meta": meta, "all": roll(rows), "view": roll(out),
            "regions": sorted({r.get("region") for r in rows if r.get("region")}),
            "rows": out[:limit], "total": len(out)}


def api_candidates(name=None, days=10, region="USA", hide_model=True, mode="", runner=""):
    name = name or NAME
    rd = run_dir(name)
    state = read_json(rd / "state.json", {}) or {}
    done = (state.get("ai") or {}).get("handoff_done") or {}
    near = []
    for s in read_jsonl(rd / "handoff_seeds.jsonl"):
        b = s.get("base") or {}
        near.append({"family": s.get("family"), "dataset": s.get("dataset"), "field": s.get("field"),
                     "alpha": b.get("alpha"), "sh": num(b.get("sharpe")), "fit": num(b.get("fitness")),
                     "tvr": num(b.get("turnover")), "pc": num(s.get("pc")), "reason": s.get("reason"),
                     "done": (done.get(s.get("family")) or {}).get("verdict"), "expr": b.get("expr")})
    ready = [{"alpha": c.get("alpha"), "dataset": c.get("dataset"), "field": c.get("field"),
              "family": c.get("family"), "pc": (c.get("verdict") or {}).get("pc"),
              "sc": (c.get("verdict") or {}).get("sc"), "expr": c.get("expr"), "ts": epoch(c.get("ts"))}
             for c in read_jsonl(rd / "candidates.jsonl")]
    pcs = pc_map()
    since = time.time() - days * 86400
    seen, passed = set(), []
    black = blacklist()
    meta, _ = field_meta()
    for r in all_rows():
        if region and r["region"] != region:
            continue
        if hide_model and any(model_like(d) for d in (r["dataset"] or "").split(" + ")):
            continue
        if (r["sh"] is None or r["fit"] is None or r["alpha"] in seen or (r["ts"] or 0) < since
                or artifact(r) or r["field"] in black or r["sh"] < PASS[0] or r["fit"] < PASS[1]):
            continue
        if mode and r["mode"] != mode:
            continue
        if runner and r["runner"] != runner:
            continue
        seen.add(r["alpha"])
        passed.append({**{k: r[k] for k in ("alpha", "dataset", "field", "sh", "fit", "tvr", "src", "expr", "ts",
                                            "region", "mode", "runner")}, "pc": pcs.get(r["alpha"]),
                       "combo": bool(r.get("combo"))})
    passed.sort(key=lambda x: (0 if (x["pc"] is not None and x["pc"] <= 0.7) else 1,
                               0 if x["mode"] == "FULL" else 1, -(x["fit"] or 0)))
    return {"ready": ready, "near": near, "passed": passed[:200]}


def api_fields(q="", dataset="", region="", min_sh=0.0, only="", hide_model=False, runner="", limit=600):
    if runner and runner not in RUNNERS:
        raise ValueError(f"未知来源 {runner}")
    rows = field_index(runner)
    ql = q.lower().strip()
    out = []
    for r in rows:
        if region and r["region"] != region:
            continue
        if dataset and r["dataset"] != dataset:
            continue
        if hide_model and model_like(r["dataset"], r["category"]):
            continue
        if ql and ql not in r["field"].lower() and ql not in (r["desc"] or "").lower() and ql not in r["dataset"].lower():
            continue
        if min_sh and abs(r["best_sh"] or 0) < min_sh:
            continue
        if only == "seed" and not r["seeds"]:
            continue
        if only == "pass" and not r["passed"]:
            continue
        if only == "untested_smart" and r["verdict"]:
            continue
        if only == "full" and not r["full_n"]:
            continue
        if only == "quick_only" and (r["full_n"] or r["full_n"] is None):
            continue
        out.append(r)
    hist = Counter()
    for r in out:
        b = abs(r["best_sh"] or 0)
        hist[min(int(b * 4), 16)] += 1
    regions = Counter(r["region"] for r in rows)
    datasets = Counter(r["dataset"] for r in rows if not region or r["region"] == region)
    return {"total": len(rows), "matched": len(out), "rows": out[:limit],
            "hist": [{"lo": i / 4, "n": hist.get(i, 0)} for i in range(17)],
            "runner_names": RUNNERS,
            "regions": regions.most_common(), "datasets": sorted(datasets)}


def api_datasets(region="USA", name=None):
    name = name or NAME
    rows = [r for r in field_index() if r["region"] == region]
    _, counts = field_meta()
    rd = run_dir(name)
    briefs = {p.stem for p in (rd / "ai" / "briefs").glob("*.json") if not p.name.endswith(".draft.json")}
    requests = {p.stem for p in (rd / "ai" / "requests").glob("*.json")}
    by = defaultdict(list)
    for r in rows:
        by[r["dataset"]].append(r)
    out = []
    for ds, rs in by.items():
        best = max(rs, key=lambda r: abs(r["best_sh"] or 0))
        verdicts = Counter(r["verdict"] for r in rs if r["verdict"])
        out.append({"dataset": ds, "tested": len(rs), "catalog": counts.get((region, ds)),
                    "seeds": sum(1 for r in rs if r["seeds"]), "passed": sum(1 for r in rs if r["passed"]),
                    "best_sh": best["best_sh"], "best_field": best["field"],
                    "category": next((r["category"] for r in rs if r["category"]), None),
                    "last": max((r["last"] or 0) for r in rs), "verdicts": dict(verdicts),
                    "brief": ds in briefs, "requested": ds in requests and ds not in briefs})
    out.sort(key=lambda x: -abs(x["best_sh"] or 0))
    regions = Counter(r["region"] for r in field_index())
    return {"region": region, "rows": out, "regions": regions.most_common()}


def api_doc(key, name=None):
    name = name or NAME
    rd = run_dir(name)
    if key == "state":
        text = (ROOT / "STATE.md").read_text(encoding="utf-8")
        cut = text.find("## 0-旧")
        return text[:cut if cut > 0 else 12000]
    if key == "candidates":
        p = rd / "candidates.md"
        return p.read_text(encoding="utf-8") if p.exists() else "还没有候选。"
    if key in ("review", "checks", "sc_valid", "pc_valid"):
        pat = {"review": "smart_review_*.md", "checks": "candidate_checks_*.md",
               "sc_valid": "local_sc_validation_*.md", "pc_valid": "pc_estimate_validation_*.md"}[key]
        files = sorted((ROOT / "40_analysis").glob(pat), key=lambda p: p.stat().st_mtime)
        return (f"{files[-1].name}\n\n" + files[-1].read_text(encoding="utf-8")) if files else "还没有生成。"
    if key == "ai_loop":
        return (ROOT / "foundation" / "ai_loop.md").read_text(encoding="utf-8")
    if key == "alert":
        return tail_text(rd / "ALERT.txt", 8000) or "没有告警。"
    if key == "watchdog_log":
        return tail_text(rd / "watchdog.log", 8000) or "没有日志。"
    if key == "worker_log":
        return tail_text(rd / "worker.log", 12000) or "没有日志。"
    if key == "collab":
        return tail_text(ROOT / "COLLAB.md", 7000)
    raise KeyError(key)


# ── 交 WorkBuddy 优化的队列（tools/wb_queue.py）────────────────────────────
def _wb():
    import wb_queue  # noqa: PLC0415
    return wb_queue


def api_wbqueue():
    wb = _wb()
    items = list(wb.state().values())
    by_alpha = {}
    for r in all_rows():
        if r["alpha"]:
            by_alpha[r["alpha"]] = r
    pcs = pc_map()
    out = []
    for it in items:
        r = by_alpha.get(it["alpha"]) or {}
        best = by_alpha.get(it.get("best") or "") or {}
        out.append({**it, "dataset": r.get("dataset"), "field": r.get("field"), "sh": r.get("sh"),
                    "fit": r.get("fit"), "tvr": r.get("tvr"), "mode": r.get("mode"), "runner": r.get("runner"),
                    "src": r.get("src"), "expr": r.get("expr"), "pc": pcs.get(it["alpha"]), "known": bool(r),
                    "best_sh": best.get("sh"), "best_fit": best.get("fit"), "best_pc": pcs.get(it.get("best") or "")})
    order = {"doing": 0, "todo": 1, "done": 2, "dropped": 3}
    out.sort(key=lambda x: (order.get(x["status"], 9), x.get("added") or ""))
    return {"rows": out, "open": sum(1 for x in out if x["status"] in ("todo", "doing"))}


def wbqueue_post(body):
    wb = _wb()
    op = body.get("op")
    if op == "add":
        ids = [str(x) for x in (body.get("ids") or [])]
        if not ids:
            raise ValueError("没有 alpha id")
        if len(ids) > 40:
            raise ValueError("一次最多 40 条")
        note = str(body.get("note") or "")[:300]
        done = wb.add(ids, note, by="user")
        return f"已交给 WorkBuddy：{' '.join(done)}"
    if op == "remove":
        aid = str(body.get("alpha") or "")
        wb.remove(aid, by="user")
        return f"{aid} 已移出队列"
    raise ValueError(f"未知操作 {op}")


# ── 控制 ────────────────────────────────────────────────────────────────
_CONTROL = threading.Lock()


def record_event(kind, **fields):
    row = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind,
           "tag": f"sm_{NAME}", **fields}
    with (RUNS / "_events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def add_directive(d, name=None):
    name = name or NAME
    try:
        import smart_policy  # noqa: PLC0415
        error = smart_policy.validate_directive(d)
    except Exception as exc:  # noqa: BLE001
        error = f"无法加载 smart_policy：{exc}"
    if error:
        raise ValueError(error)
    d = {**d, "by": "panel", "ts": datetime.now().astimezone().isoformat(timespec="seconds")}
    path = run_dir(name) / "ai" / "directives.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")


def _env():
    return {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def control(action, slots=6, name=None):
    name = name or NAME
    with _CONTROL:
        if action == "start":
            if not 1 <= int(slots) <= 8:
                raise ValueError("槽位必须是 1~8（账号共 8 槽）")
            if alive(lock_owner(WATCHDOG_LOCK), stale=60):
                return "守护已在运行，不重复启动"
            flags = (0x00000010 | 0x00000200) if os.name == "nt" else 0   # 新控制台窗口 + 新进程组
            proc = subprocess.Popen([sys.executable, "-X", "utf8", "-u", str(TOOLS / "smart_watchdog.py"),
                                     "--slots", str(int(slots)), *START_ARGS], cwd=ROOT, env=_env(),
                                    creationflags=flags)
            record_event("panel_start", pid=proc.pid, slots=int(slots))
            extra = "；WorkBuddy 现在没有空槽，它投的会被平台拒（429）" if int(slots) >= 8 else (
                "；WorkBuddy 只剩 1 槽" if int(slots) == 7 else "")
            return f"已启动守护（PID {proc.pid}，{int(slots)} 槽，每次批量 7 条）。守护会在新窗口里运行，并拉起主脚本{extra}"
        if action == "stop":
            wd = _watchdog_module()
            if not wd:
                raise RuntimeError("无法加载 smart_watchdog，不能安全结束进程")
            done, killed = [], set()
            owner = lock_owner(WATCHDOG_LOCK)
            if owner.get("pid") and alive(owner, stale=60):
                ok, why = verified(owner)
                if not ok:
                    raise RuntimeError(f"守护：{why}，未动手")
                if not wd.kill_process(owner["pid"]):
                    raise RuntimeError(f"结束守护 PID {owner['pid']} 失败")
                done.append(f"守护 PID {owner['pid']}")
                killed.add(owner["pid"])
            for lock in WORKER_LOCKS:
                o = lock_owner(lock)
                if o.get("pid") and o["pid"] not in killed and alive(o):
                    ok, why = verified(o)
                    if not ok:
                        raise RuntimeError(f"主脚本：{why}，未动手（守护已停）" if done else f"主脚本：{why}，未动手")
                    if not wd.kill_process(o["pid"]):
                        raise RuntimeError(f"结束主脚本 PID {o['pid']} 失败")
                    done.append(f"主脚本 PID {o['pid']}")
                    killed.add(o["pid"])
            record_event("panel_stop", stopped=done)
            return ("已停止：" + "、".join(done) + "。在途模拟在平台上照跑，下次启动时对账收回") if done \
                else "没有在跑的守护或主脚本"
        if action in ("pause", "resume"):
            add_directive({"op": action}, name)
            return ("已发出暂停：30 秒内生效，在途照收，只停新投递" if action == "pause"
                    else "已发出继续：30 秒内恢复投递")
        if action == "slots":
            add_directive({"op": "slots", "value": int(slots)}, name)
            return f"已把槽位上限改为 {int(slots)}（不会超过启动时的槽位）"
        raise ValueError(f"未知操作 {action}")


# ── 常用任务 ────────────────────────────────────────────────────────────
_TASKS: dict = {}
_TASK_LOCK = threading.Lock()


ID_TASKS = {"read_candidates", "lc_validate_sc"}   # 这些任务可以在后面跟 alpha id
_ALPHA_ID = re.compile(r"^[A-Za-z0-9]{8}$")


def start_task(key, ids=None):
    if key not in TASKS:
        raise ValueError("未知任务")
    title, argv, timeout = TASKS[key]
    ids = [str(x).strip() for x in (ids or []) if str(x).strip()]
    if ids:
        if key not in ID_TASKS:
            raise ValueError("这个任务不接受 alpha id")
        bad = [x for x in ids if not _ALPHA_ID.match(x)]
        if bad:
            raise ValueError(f"不像 alpha id：{' '.join(bad[:5])}")
        ids = list(dict.fromkeys(ids))
        if len(ids) > 40:
            raise ValueError(f"一次最多 40 条（现在 {len(ids)} 条）")
        argv = [*argv, *ids]
        title = f"{title} · {len(ids)} 条"
    with _TASK_LOCK:
        for t in _TASKS.values():
            if t["key"] == key and t["rc"] is None:
                return t["id"]
        tid = f"{key}-{int(time.time())}"
        log = run_dir() / "panel_tasks" / f"{tid}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        task = {"id": tid, "key": key, "title": title, "log": log, "started": time.time(), "rc": None}
        _TASKS[tid] = task

    def runner():
        with log.open("w", encoding="utf-8") as out:
            try:
                proc = subprocess.run([sys.executable, "-X", "utf8", "-u", *argv], cwd=ROOT, env=_env(),
                                      stdout=out, stderr=subprocess.STDOUT, timeout=timeout)
                task["rc"] = proc.returncode
            except subprocess.TimeoutExpired:
                out.write(f"\n超时（{timeout} 秒），已结束\n")
                task["rc"] = -1
            except Exception as exc:  # noqa: BLE001
                out.write(f"\n启动失败：{exc}\n")
                task["rc"] = -2

    threading.Thread(target=runner, daemon=True).start()
    return tid


def task_status(tid):
    t = _TASKS.get(tid)
    if not t:
        raise KeyError(tid)
    return {"id": tid, "title": t["title"], "rc": t["rc"], "running": t["rc"] is None,
            "seconds": round(time.time() - t["started"]), "output": tail_text(t["log"], 30000)}


# ── HTTP ────────────────────────────────────────────────────────────────
TOKEN = secrets.token_urlsafe(18)


class Handler(BaseHTTPRequestHandler):
    server_version = "brain-lab-panel"

    def log_message(self, fmt, *args):  # 安静
        pass

    def _host_ok(self):
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else (
            json.dumps(body, ensure_ascii=False, default=list).encode("utf-8") if not isinstance(body, str)
            else body.encode("utf-8"))
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            return self._send(403, {"error": "只接受本机访问"})
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path in ("/", "/index.html"):
                html = HTML.read_text(encoding="utf-8").replace("__TOKEN__", TOKEN).replace("__NAME__", NAME)
                html = html.replace("<h1>brain-lab 回测面板</h1>", f"<h1>brain-lab 回测面板 · {PLAN_LABEL}</h1>", 1)
                html = html.replace("<title>brain-lab 回测面板</title>", f"<title>{PLAN_LABEL} · brain-lab 回测面板</title>", 1)
                if DEFAULT_SLOTS != 6:
                    html = html.replace('<option value="6" selected>6</option>', '<option value="6">6</option>', 1)
                    html = html.replace(f"<option>{DEFAULT_SLOTS}</option>",
                                        f"<option selected>{DEFAULT_SLOTS}</option>", 1)
                return self._send(200, html, "text/html; charset=utf-8")
            if url.path == "/api/status":
                return self._send(200, api_status())
            if url.path == "/api/results":
                return self._send(200, api_results(limit=int(q.get("limit", 800))))
            if url.path == "/api/candidates":
                return self._send(200, api_candidates(days=int(q.get("days", 10)), region=q.get("region", "USA"),
                                                      hide_model=q.get("hide_model", "1") == "1",
                                                      mode=q.get("mode", ""), runner=q.get("runner", "")))
            if url.path == "/api/fields":
                return self._send(200, api_fields(q.get("q", ""), q.get("dataset", ""), q.get("region", ""),
                                                  float(q.get("min_sh") or 0), q.get("only", ""),
                                                  q.get("hide_model", "0") == "1", q.get("runner", "")))
            if url.path == "/api/datasets":
                return self._send(200, api_datasets(q.get("region", "USA")))
            if url.path == "/api/doc":
                return self._send(200, {"title": DOCS.get(q.get("key"), ""), "text": api_doc(q.get("key"))})
            if url.path == "/api/task":
                return self._send(200, task_status(q.get("id")))
            if url.path == "/api/wbqueue":
                return self._send(200, api_wbqueue())
            if url.path == "/api/submitted":
                return self._send(200, api_submitted(q.get("since", ""), q.get("region", ""), q.get("q", ""),
                                                     q.get("u26", ""), int(q.get("limit", 400))))
            if url.path == "/api/meta":
                return self._send(200, {"tasks": {k: v[0] for k, v in TASKS.items()}, "docs": DOCS})
            return self._send(404, {"error": "not found"})
        except KeyError as exc:
            return self._send(404, {"error": f"不存在：{exc}"})
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": f"{type(exc).__name__}: {exc}"})

    def do_POST(self):  # noqa: N802
        if not self._host_ok() or self.headers.get("X-Panel-Token") != TOKEN:
            return self._send(403, {"error": "令牌不对或非本机访问"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/api/control":
                return self._send(200, {"message": control(body.get("action"), body.get("slots", 6))})
            if self.path == "/api/task":
                return self._send(200, {"id": start_task(body.get("key"), body.get("ids"))})
            if self.path == "/api/wbqueue":
                return self._send(200, {"message": wbqueue_post(body)})
            return self._send(404, {"error": "not found"})
        except (ValueError, RuntimeError) as exc:
            return self._send(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            return self._send(500, {"error": f"{type(exc).__name__}: {exc}"})


def main(argv=None):
    global NAME, WATCHDOG_LOCK, WORKER_LOCKS, START_ARGS, DEFAULT_SLOTS, PLAN_LABEL  # noqa: PLW0603
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--name", default=NAME, help="Smart Machine 计划名（默认 = USA 主线）")
    ap.add_argument("--slots", type=int, default=None, help="「启动回测」默认槽位")
    ap.add_argument("--daily-hook", default=None, help="面板启动守护时带上的每日任务，例如 tools/port_to_asi.py")
    ap.add_argument("--open", action="store_true", help="启动后打开浏览器")
    a = ap.parse_args(argv)
    if a.name != NAME:                    # 第二个计划（例如 asi_pp）：守护锁、主脚本锁、启动参数都按计划名分开
        WATCHDOG_LOCK = f".smart_watchdog_{a.name}.lock"
        WORKER_LOCKS = (f".smart_{a.name}.lock",)
        START_ARGS = ["--name", a.name] + (["--daily-hook", a.daily_hook] if a.daily_hook else [])
        plan = read_json(RUNS / f"smart_{a.name}" / "plan.json", {}) or {}
        st = plan.get("settings") or {}
        PLAN_LABEL = f"{st.get('region', a.name)} {st.get('universe', '')}".strip() + (
            " Power Pool" if plan.get("profile") == "power_pool" else "")
        DEFAULT_SLOTS = a.slots or 2
    elif a.slots:
        DEFAULT_SLOTS = a.slots
    NAME = a.name
    TASKS["status"] = ("回测器进度", ["tools/smart_machine.py", "--status", "--name", NAME], 60)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    except OSError as exc:
        raise SystemExit(f"端口 {a.port} 被占用（{exc}）。面板可能已经开着：直接打开 http://127.0.0.1:{a.port}")
    url = f"http://127.0.0.1:{a.port}"
    print(f"brain-lab 面板：{url}（只监听本机；Ctrl+C 退出，退出面板不影响回测）", flush=True)
    threading.Thread(target=lambda: (field_index(), field_meta()), daemon=True).start()   # 预热
    if a.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
