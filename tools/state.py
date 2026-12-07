# -*- coding: utf-8 -*-
"""统一状态 + 事件流（借鉴群里那个「执行实时看板」的文件协议）。

设计原则
    1. **只读观测**：本模块只写文件，不碰模拟配额、不提交 alpha
    2. **三段文件**：
       - `30_runs/_state.json`        当前状态（覆盖写，一页看全）
       - `30_runs/_events.jsonl`      事件流（追加写，永不改历史）
       - `50_delivery/pending_submit.json`  待提交队列（机器可读）
    3. 任何 agent / UI 读这三个文件就能还原现场

事件分类（比「成功/失败」细得多，这是看板里最值得学的一点）
    ok            真跑成功
    http_429      平台并发卡槽满（可退避重试）
    bad_expr      表达式/字段构造错误（不该重试，要改表达式）
    no_alpha      POST 成功但没拿到 alpha/sim id
    budget_end    配额/预算用尽
    local_timeout 本地等待超时
    empty_body    200 但 body 为空（还在算）

用法
    from state import event, set_state, add_pending
    event("ok", tag="big1", chunk=3, alpha="ABC123")
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "30_runs"
STATE = RUNS / "_state.json"
EVENTS = RUNS / "_events.jsonl"
PENDING = ROOT / "50_delivery" / "pending_submit.json"


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def event(kind: str, **fields) -> None:
    """追加一条事件（永不改历史）。"""
    RUNS.mkdir(parents=True, exist_ok=True)
    rec = {"ts": _now(), "kind": kind, **fields}
    with EVENTS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def set_state(**kv) -> dict:
    """覆盖写当前状态（文件缺失字段保留）。"""
    RUNS.mkdir(parents=True, exist_ok=True)
    cur = {}
    if STATE.exists():
        try:
            cur = json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            cur = {}
    cur.update(kv)
    cur["updated"] = _now()
    STATE.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return cur


def add_pending(alpha: str, **meta) -> None:
    """把候选写进待提交队列（机器可读版 manual_ready）。"""
    PENDING.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    if PENDING.exists():
        try:
            rows = json.loads(PENDING.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            rows = []
    if not isinstance(rows, list):
        rows = []
    rows = [r for r in rows if r.get("alpha") != alpha]
    rows.append({"alpha": alpha, "added": _now(), **meta})
    PENDING.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def classify(resp) -> str:
    """把一次 POST /simulations 的响应归类成上面那几种 kind。"""
    if resp is None:
        return "local_timeout"
    code = getattr(resp, "status_code", 0)
    text = (getattr(resp, "text", "") or "")[:400]
    if code == 429 or "CONCURRENT" in text:
        return "http_429"
    if code == 400:
        low = text.lower()
        if any(k in low for k in ("unexpected", "not support", "unknown variable",
                                  "invalid", "cannot", "missing")):
            return "bad_expr"
        return "bad_expr"
    if code >= 300:
        return "no_alpha"
    return "ok"
