"""Bounded, receipt-first execution for Alpha Machine waves."""
from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

from requests import RequestException

import wave
from jobkey import effective_settings, job_key, UnparseableExpression

API = wave.API
FINAL = {"OK", "REUSED", "PERMANENT", "UNVERIFIED", "BLACKLISTED"}
POLL_SECONDS = 15
DETAIL_ATTEMPTS = 3


def read_json(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save_json(path, data):
    pending = path.with_suffix(path.suffix + ".tmp")
    with pending.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.flush()
        os.fsync(handle.fileno())
    pending.replace(path)


def append_results(path, rows):
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def record(job, status, **fields):
    return {"job": job["job"], "tag": job["tag"], "jobkey": job["jobkey"],
            "status": status, **fields}


def simulation_url(location):
    if not location:
        return None
    url = urljoin(f"{API}/simulations/", location)
    parts = urlparse(url)
    if parts.scheme == "https" and parts.netloc == urlparse(API).netloc:
        if parts.path.startswith("/simulations/") and parts.path.rstrip("/") != "/simulations":
            return url
    return None


def fetch(client, url):
    try:
        response = client.s.get(url, timeout=(7, 15), allow_redirects=False)
        if response.status_code == 401:
            client.login()
            return None
        if response.status_code == 200 and not response.headers.get("Retry-After"):
            return response.json()
    except (RequestException, ValueError):
        pass
    return None


def _gone(client, url):
    """回执是否已被平台回收（HTTP 404）。2026-11-23：旧版把 404 当「还在跑」，
    主脚本因此空转 29 小时（11-22 04:44 → 11-23 09:28）。"""
    try:
        return client.s.get(url, timeout=(7, 15), allow_redirects=False).status_code == 404
    except RequestException:
        return False


def collect(client, receipt, jobs, spec):
    """Resolve children by verified expression and settings, independent of order."""
    url = receipt["url"]
    parent = fetch(client, url)
    if parent is None and _gone(client, url):
        if receipt.get("detail_attempts", 0) + 1 < DETAIL_ATTEMPTS:
            return True, None
        return True, [record(job, "UNVERIFIED", sim=url,
                             detail="回执 HTTP 404，平台已回收，待按表达式核对 BRAIN 历史，不重复投递")
                      for job in jobs]
    if not parent or parent.get("status") not in {"COMPLETE", "ERROR", "FAIL", "CANCELLED"}:
        return False, None
    children = parent.get("children") or []
    payloads = []
    incomplete = False
    if len(jobs) == 1:
        payloads.append((url, parent))
    else:
        for child in children:
            child_url = simulation_url(child) if isinstance(child, str) else None
            data = fetch(client, child_url) if child_url else None
            if not data or not (data.get("alpha") or data.get("status") in
                                {"ERROR", "FAIL", "CANCELLED"}):
                incomplete = True
                continue
            payloads.append((child_url, data))
    matched = {}
    for child_url, data in payloads:
        alpha = data.get("alpha")
        if not alpha:
            continue
        if not isinstance(alpha, str) or not alpha.isalnum():
            continue
        detail = fetch(client, f"{API}/alphas/{alpha}")
        metrics = (detail or {}).get("is") or {}
        values = {name: metrics.get(name) for name in ("sharpe", "fitness", "turnover")}
        if not all(type(v) in (int, float) and math.isfinite(v) for v in values.values()):
            incomplete = True
            continue
        code = (detail.get("regular") or {}).get("code") or ""
        settings = detail.get("settings") or {}
        for job in jobs:
            expected = effective_settings(spec["settings"], job["case"].get("settings"))
            observed = {key: settings.get(key) for key in expected}
            try:
                key = job_key(code, observed, detail.get("type") or "REGULAR")
            except UnparseableExpression:
                continue
            if key == job["jobkey"]:
                matched[job["job"]] = record(job, "OK", alpha=alpha, sim=url, child=child_url,
                                              **values)
    if incomplete and receipt.get("detail_attempts", 0) + 1 < DETAIL_ATTEMPTS:
        return True, None
    return True, [matched.get(job["job"]) or record(
        job, "UNVERIFIED", sim=url, detail="模拟已结束，未取得可对应的表达式、设置及指标")
        for job in jobs]


def step(client, directory: Path, spec: dict, slots: int):
    """Advance at most one platform request group. A saved receipt always wins."""
    journal = directory / "receipt.json"
    results = directory / "results.jsonl"
    jobs = [json.loads(line) for line in (directory / "jobs.jsonl").read_text(
        encoding="utf-8").splitlines() if line.strip()]
    by_id = {job["job"]: job for job in jobs}
    state = read_json(journal, {})
    if state.get("phase") == "sending":
        return "uncertain", "投递回执未知，需核对平台记录"
    if state.get("phase") == "poll":
        terminal, rows = collect(client, state, [by_id[key] for key in state["jobs"]], spec)
        if rows is None:
            if terminal:
                save_json(journal, {**state, "detail_attempts": state.get("detail_attempts", 0) + 1})
            return "waiting", state["url"]
        append_results(results, rows)
        save_json(journal, {"single_only": state.get("single_only", False)})
        return "progress", f"收回 {len(rows)} 条回执"

    if slots == 0:
        return "done", ""

    latest = wave._load_results(directory)
    pending = [job for job in jobs if latest.get(job["job"], {}).get("status") not in FINAL]
    blacklist = wave.load_blacklist()
    blocked = [job for job in pending if blacklist.intersection(job["case"].get("fields", []))]
    if blocked:
        append_results(results, [record(job, "BLACKLISTED", detail="字段黑名单")
                                 for job in blocked])
        return "progress", f"黑名单拦截 {len(blocked)} 条未投递作业"
    reused = [job for job in pending if job.get("reused")]
    if reused:
        rows = []
        for job in reused:
            source = job["reuse_from"]
            rows.append(record(job, "REUSED", reuse_from=source,
                               **{k: source.get(k) for k in ("alpha", "sharpe", "fitness", "turnover")}))
        append_results(results, rows)
        return "progress", f"复用 {len(rows)} 条"
    if not pending:
        return "done", ""

    batch = pending[:1 if state.get("single_only") or state.get("retry_single") else slots]
    bodies = [{"type": "REGULAR", "regular": job["case"]["expr"],
               "settings": effective_settings(spec["settings"], job["case"].get("settings"))}
              for job in batch]
    if not all(job["jobkey"] for job in batch):
        raise ValueError("作业键无法核验")
    sending = {**state, "phase": "sending", "jobs": [job["job"] for job in batch],
               "sent_at": time.time()}
    save_json(journal, sending)
    try:
        response = client.s.post(f"{API}/simulations",
                                 json=bodies[0] if len(bodies) == 1 else bodies,
                                 timeout=(7, 15), allow_redirects=False)
    except RequestException:
        return "uncertain", "网络中断，平台是否收到模拟未确认"
    url = simulation_url(response.headers.get("Location"))
    if response.status_code in (200, 201, 202) and url:
        save_json(journal, {**sending, "phase": "poll", "url": url})
        return "waiting", url
    if response.status_code in (400, 422):
        if len(batch) == 1:
            append_results(results, [record(batch[0], "PERMANENT",
                                             detail=response.text[:300])])
        save_json(journal, {**state, "single_only": True})
        return "progress", f"HTTP {response.status_code}，隔离拒绝作业"
    if response.status_code == 429:
        if len(batch) > 1:
            save_json(journal, {**state, "retry_single": True})
            return "retry", "HTTP 429，下一次按单条投递"
        save_json(journal, state)
        return "retry", "HTTP 429，等待后重试单条"
    if response.status_code in (401, 403):
        save_json(journal, state)
        if response.status_code == 401:
            client.login()
        return "retry", f"HTTP {response.status_code}"
    return "uncertain", f"HTTP {response.status_code}，未取得可核验回执"
