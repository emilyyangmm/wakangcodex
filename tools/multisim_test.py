# -*- coding: utf-8 -*-
"""测一下：批量模拟（一次 POST 5 条）在平台上算几个槽、比单条快多少。

做法
  1. 给主回测器发「暂停投递」，等它在途清零（一般 3~6 分钟）；WorkBuddy 的 2 槽不动。
  2. 连续投 3 个批量模拟（每个 5 条 QUICK），再投 1 条单模拟当对照。
     - 第 2 个批量就被拒（429）⇒ 平台按条算槽（5 条 = 5 槽），批量没有好处。
     - 3 个都收下（15 条同时在跑，超过账号 8 槽）⇒ 平台按「次」算槽，批量能提速。
  3. 等全部算完，比较「每条平均用时」，结果写成 wave 格式，主回测器以后会直接复用，不白跑。
  4. 无论成功、出错还是 Ctrl+C，最后都会发「继续投递」。

用法（项目根目录）
  .\\py.cmd -u tools\\multisim_test.py            # 一共 16 条 QUICK 回测，约 10~25 分钟
  .\\py.cmd -u tools\\multisim_test.py --no-pause # 不暂停主回测器（结果可能受它占槽影响）
结果：终端打印 + 40_analysis/multisim_test_<时间>.md
只做回测，不提交。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tools"))
from brain_client import BrainClient  # noqa: E402
from jobkey import UnparseableExpression, effective_settings, job_key  # noqa: E402
from stage1 import make_cases  # noqa: E402
import smart_policy as P  # noqa: E402

API = "https://api.worldquantbrain.com"
RUNS = ROOT / "30_runs"
N_MULTI, PER_MULTI = 3, 5


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def read_json(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def append_jsonl(p, row):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    with Path(p).open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def active_name():
    try:
        import smart_watchdog  # noqa: PLC0415
        return smart_watchdog.RUN_NAME
    except Exception:  # noqa: BLE001
        return "usa_d1_ra"


# ── 主回测器暂停 / 继续 ─────────────────────────────────────────────────
def directive(run_dir, op):
    d = {"op": op, "by": "multisim_test", "note": "批量模拟计槽测试", "ts": now_iso()}
    err = P.validate_directive(d)
    if err:
        raise RuntimeError(err)
    append_jsonl(run_dir / "ai" / "directives.jsonl", d)


def wait_drained(run_dir, timeout=900):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        pg = read_json(run_dir / "progress.json", {}) or {}
        paused = (pg.get("ai") or {}).get("paused")
        inflight = pg.get("inflight")
        if (paused, inflight) != last:
            log(f"主回测器：{'已暂停' if paused else '还没读到暂停'}，在途 {inflight}")
            last = (paused, inflight)
        if paused and inflight == 0:
            return True
        time.sleep(15)
    return False


# ── 平台 ────────────────────────────────────────────────────────────────
def req(c, method, url, **kw):
    for _ in range(3):
        r = c._request(method, url, **kw)
        if r.status_code == 401:
            c.login()
            continue
        return r
    return r


def body_text(r):
    try:
        return json.dumps(r.json(), ensure_ascii=False)[:300]
    except Exception:  # noqa: BLE001
        return (r.text or "")[:300]


def post(c, payload):
    r = req(c, "POST", f"{API}/simulations", json=payload)
    loc = r.headers.get("Location") if r.status_code < 300 else None
    if loc:   # 一收下就落盘，丢了也能找回
        with (ROOT / "_sim_trail.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "sim": loc,
                                "n": len(payload) if isinstance(payload, list) else 1,
                                "by": "multisim_test"}, ensure_ascii=False) + "\n")
    return r.status_code, loc, (None if loc else body_text(r))


def poll_done(c, url, timeout=1800):
    """返回 (完成时刻, 最后一次的 JSON)。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            r = req(c, "GET", url)
        except Exception:  # noqa: BLE001
            time.sleep(15)
            continue
        ra = r.headers.get("Retry-After")
        if r.status_code == 200 and not ra:
            try:
                j = r.json()
            except ValueError:
                j = {}
            if j.get("status") in ("COMPLETE", "ERROR", "FAIL", "WARNING") or j.get("alpha") or j.get("children"):
                return time.time(), j
        time.sleep(min(max(float(ra or 5), 3), 15))
    return None, {}


def metrics(c, aid):
    try:
        r = req(c, "GET", f"{API}/alphas/{aid}")
        m = (r.json().get("is") or {}) if r.status_code == 200 else {}
    except Exception:  # noqa: BLE001
        m = {}
    return {"sharpe": m.get("sharpe"), "fitness": m.get("fitness"), "turnover": m.get("turnover"),
            "margin_bp": round((m.get("margin") or 0) * 1e4, 2) if m.get("margin") is not None else None}


# ── 主流程 ──────────────────────────────────────────────────────────────
def pick_fields(name, n):
    plan = read_json(RUNS / f"smart_{name}" / "plan.json", {}) or {}
    state = read_json(RUNS / f"smart_{name}" / "state.json", {}) or {}
    fields = plan.get("fields") or []
    start = min(len(fields), int(state.get("cursor") or 0) + 300)   # 远离回测器正在跑的位置
    out = fields[start:start + n] or fields[-n:]
    if len(out) < n:
        raise SystemExit("计划里字段不够")
    return plan.get("settings") or {}, out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--no-pause", action="store_true", help="不暂停主回测器")
    a = ap.parse_args(argv)
    name = active_name()
    run_dir = RUNS / f"smart_{name}"
    base, fields = pick_fields(name, N_MULTI + 1)
    tag = f"mstest_{datetime.now():%Y%m%d_%H%M}"
    wdir = RUNS / f"wave_{tag}"
    (wdir).mkdir(parents=True, exist_ok=True)
    (wdir / "spec.json").write_text(json.dumps({"tag": tag, "region": base.get("region", "USA"),
                                                "universe": base.get("universe"), "delay": base.get("delay", 1),
                                                "theme": "multisim_test", "settings": base},
                                               ensure_ascii=False, indent=1), encoding="utf-8")
    groups = []
    seq = 0
    for f in fields:
        jobs = []
        for case in make_cases([(f["dataset"], f["field"], f.get("type") or "MATRIX", f.get("alphas"))])[:PER_MULTI]:
            st = effective_settings(base, case.get("settings"))
            try:
                key = job_key(case["expr"], st, "REGULAR")
            except UnparseableExpression:
                key = None
            seq += 1
            job = {"job": f"{tag}-{seq:04d}", "tag": tag, "jobkey": key, "settings": st,
                   "stage": "FIRST", "case": {**case, "dataset": f["dataset"], "fields": [f["field"]]}}
            append_jsonl(wdir / "jobs.jsonl", job)
            jobs.append(job)
        groups.append(jobs)
    single_group = groups[-1][:1]
    multi_groups = [g for g in groups[:N_MULTI] if len(g) >= 2]

    c = BrainClient()
    c.login()
    paused_by_me = False
    lines = [f"# 批量模拟计槽测试 · {now_iso()}", "",
             f"主回测器计划 {name}；每个批量 {PER_MULTI} 条 QUICK；结果在 `30_runs/wave_{tag}/`（主回测器会复用）。", ""]
    try:
        if not a.no_pause and (RUNS / ".smart_watchdog.lock").exists():
            directive(run_dir, "pause")
            paused_by_me = True
            log("已发出「暂停投递」，等主回测器在途清零（最多 15 分钟）…")
            if not wait_drained(run_dir):
                log("15 分钟没清零，照样开始测（结果要打折看）")
                lines.append("⚠ 主回测器在途没清零就开始了。")
        posted = []   # (类型, jobs, 状态码, url, 错误, 投递时刻)
        for i, g in enumerate(multi_groups, 1):
            payload = [{"type": "REGULAR", "settings": j["settings"], "regular": j["case"]["expr"]} for j in g]
            code, url, err = post(c, payload)
            log(f"批量 {i}（{len(g)} 条）→ HTTP {code} {'收下' if url else '被拒：' + str(err)}")
            posted.append(("multi", g, code, url, err, time.time()))
            if not url:
                break
            time.sleep(2)
        j = single_group[0]
        code, url, err = post(c, {"type": "REGULAR", "settings": j["settings"], "regular": j["case"]["expr"]})
        log(f"单条对照 → HTTP {code} {'收下' if url else '被拒：' + str(err)}")
        posted.append(("single", single_group, code, url, err, time.time()))

        accepted = [p for p in posted if p[3]]
        log(f"等 {len(accepted)} 个模拟算完…")
        timing = []
        for kind, g, code, url, err, t_post in accepted:
            t_done, js = poll_done(c, url)
            secs = (t_done - t_post) if t_done else None
            alphas = []
            if kind == "single":
                alphas = [js.get("alpha")]
            else:
                for child in js.get("children") or []:
                    _, cj = poll_done(c, f"{API}/simulations/{child}", timeout=300)
                    alphas.append(cj.get("alpha"))
            if len(alphas) != len(g):
                log(f"  {kind} 返回 {len(alphas)} 条，提交 {len(g)} 条，对不上，不写结果")
                alphas = [None] * len(g)
            for job, aid in zip(g, alphas):
                row = {"job": job["job"], "tag": tag, "jobkey": job["jobkey"], "ts": now_iso(),
                       "status": "OK" if aid else "NO_ALPHA", "alpha": aid, "sim": url.rsplit("/", 1)[-1],
                       "mode": "QUICK", "stage": "FIRST"}
                if aid:
                    row.update(metrics(c, aid))
                append_jsonl(wdir / "results.jsonl", row)
            ok = sum(1 for x in alphas if x)
            timing.append((kind, len(g), ok, secs))
            log(f"  {kind}（{len(g)} 条）用时 {secs / 60:.1f} 分钟，拿到 {ok} 个 alpha" if secs else f"  {kind} 超时")

        # 结论
        codes = [(p[0], p[2], p[4]) for p in posted]
        n_multi_ok = sum(1 for p in posted if p[0] == "multi" and p[3])
        if n_multi_ok == 0:
            verdict = "第 1 个批量就被拒：账号槽位当时已满（可能是 WorkBuddy 或主回测器没停干净），这次测不出来，换个时间再跑。"
        elif n_multi_ok == 1 and len(multi_groups) > 1:
            verdict = (f"第 2 个批量被拒（{codes[1][1]}）：平台**按条算槽**，{PER_MULTI} 条的批量占 {PER_MULTI} 个槽。"
                       "批量模拟没有提速作用，主回测器保持单条投递。")
        elif n_multi_ok >= 2:
            verdict = (f"{n_multi_ok} 个批量（{n_multi_ok * PER_MULTI} 条）同时被收下，超过账号 8 槽："
                       "平台**按次算槽**，批量能提速，见下面的用时比较。")
        else:
            verdict = "结果不完整，见下表。"
        single = next((t for t in timing if t[0] == "single" and t[3]), None)
        multis = [t for t in timing if t[0] == "multi" and t[3]]
        speed = ""
        if single and multis:
            per_single = single[3] / 60
            per_multi = sum(t[3] for t in multis) / len(multis) / 60
            speed = (f"单条用时 {per_single:.1f} 分钟；批量（{PER_MULTI} 条）平均 {per_multi:.1f} 分钟。"
                     f"若按次算槽，同一个槽每小时约 {60 / per_single:.0f} 条（单条）对 {60 / per_multi * PER_MULTI:.0f} 条（批量）。")
        lines += ["## 结论", "", verdict, "", speed, "", "## 投递", "", "| 类型 | 条数 | HTTP | 被拒原因 |", "|---|---:|---:|---|"]
        for kind, g, code, url, err, _ in posted:
            lines.append(f"| {kind} | {len(g)} | {code} | {err or '-'} |")
        lines += ["", "## 用时", "", "| 类型 | 条数 | 拿到 alpha | 分钟 |", "|---|---:|---:|---:|"]
        for kind, n, ok, secs in timing:
            lines.append(f"| {kind} | {n} | {ok} | {secs / 60:.1f} |" if secs else f"| {kind} | {n} | {ok} | 超时 |")
        print("\n" + "\n".join(lines[4:8]))
    finally:
        if paused_by_me:
            try:
                directive(run_dir, "resume")
                log("已发出「继续投递」，主回测器 30 秒内恢复")
            except Exception as exc:  # noqa: BLE001
                log(f"⚠ 发「继续投递」失败：{exc}。请在面板里点「继续投递」！")
        out = ROOT / "40_analysis" / f"multisim_test_{datetime.now():%Y%m%d_%H%M}.md"
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        log(f"报告：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
