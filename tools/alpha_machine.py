"""Alpha Machine with local field pools and a resumable USA/D1 pipeline."""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict, deque
from contextlib import closing
from datetime import date
from itertools import zip_longest
from pathlib import Path
import re
import sqlite3
import sys
import time

from requests import RequestException

import machine_runner as runner
import wave
from stage1 import BASE, PARTNER_REGIONS, TARGET, make_cases

ROOT = wave.ROOT
sys.path.insert(0, str(ROOT / "foundation"))
from gates import FITNESS_MIN, SECOND_ORDER_MIN, SHARPE_MIN
from machine_refine import (SEED_MIN, next_refinement, refinement_coverage,
                            submission_review, timing_parents)
import local_sc
from run import preflight

POOLS = {"intersection": (1, 2), "sweet": (11, 20), "blue": (0, 0)}
GROUPS = ("industry", "subindustry")
GATES = ("volume > ts_mean(volume,20)",)


def field_plan(partner, pools, fields_per_batch, datasets, limit=None, *, previously_screened=()):
    used_file = ROOT / "foundation" / "used_fields.txt"
    excluded = {line.strip() for line in used_file.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")} if used_file.exists() else set()
    excluded.update(wave.load_blacklist())
    excluded.update(previously_screened)
    catalog = ROOT / "foundation" / "field_meta.sqlite"
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        records = db.execute("""
            SELECT u.dataset, u.field, u.type, u.alphas, u.created, u.sec_cov,
                   p.sec_cov AS partner_coverage
              FROM field_meta AS u
              LEFT JOIN field_meta AS p ON p.region=? AND p.field=u.field
                   AND p.dataset=u.dataset AND p.type=u.type
             WHERE u.region='USA' AND u.type IN ('MATRIX','VECTOR') AND u.sec_cov>=0.9
                   AND u.dataset IS NOT NULL AND lower(u.category) != 'model'
                   AND (u.alphas BETWEEN 0 AND 2 OR u.alphas BETWEEN 11 AND 20)
             ORDER BY coalesce(u.created,'') DESC, p.sec_cov DESC, u.sec_cov DESC, u.field
        """, (partner,)).fetchall()
    queues = {}
    totals = {}
    for pool in pools:
        lo, hi = POOLS[pool]
        by_dataset = defaultdict(deque)
        for row in records:
            if not lo <= row["alphas"] <= hi or row["field"] in excluded:
                continue
            if datasets and row["dataset"] not in datasets:
                continue
            if pool == "intersection" and row["partner_coverage"] is None:
                continue
            by_dataset[row["dataset"]].append(dict(row))
        totals[pool] = sum(map(len, by_dataset.values()))
        selected = 0
        chunks = []
        while by_dataset and (limit is None or selected < limit):
            # 每次从最新一组中的一个数据集取小批；轮转时重新比较各组队首。
            ds = max(by_dataset, key=lambda d: by_dataset[d][0]["created"] or "")
            rows = by_dataset.pop(ds)
            cap = fields_per_batch if limit is None else min(fields_per_batch, limit - selected)
            batch = [rows.popleft() for _ in range(min(cap, len(rows)))]
            chunks.append({"pool": pool, "dataset": ds, "fields": batch})
            selected += len(batch)
            if rows:
                by_dataset[ds] = rows
        queues[pool] = chunks
    order = [batch for turn in zip_longest(*queues.values()) for batch in turn if batch is not None]
    return order, totals


def spec_for(name, number, stage, batch, cases, partner, settings, refine=False):
    tag = f"am_{name}_{number:05d}_{stage}"
    target = dict(TARGET)
    if stage == "group":
        target.update(zip(("sharpe_min", "fitness_min"), SECOND_ORDER_MIN))
    full_mode = stage in {"full", "decay"}
    if full_mode:
        target.update(sharpe_min=SHARPE_MIN, fitness_min=FITNESS_MIN)
    if refine and stage in {"expand", "timing"}:
        minimum = SEED_MIN if stage == "expand" else SECOND_ORDER_MIN
        target.update(zip(("sharpe_min", "fitness_min"), minimum))
    return {
        "tag": tag, "research_id": tag, "region": "USA", "universe": settings["universe"],
        "delay": 1, "theme": f"alpha_machine_{stage}", "pool": batch["pool"],
        "settings": {**settings, "simulationMode": "FULL" if full_mode else "QUICK"},
        "partner_region": partner if batch["pool"] == "intersection" else None,
        "partner_trigger": "USA_SUBMIT_READY", "strict_single_dataset": True,
        "require_turnover": full_mode,
        "target": target, "fields": list(dict.fromkeys(c["fields"][0] for c in cases)),
        "cases": [{**case, "tag": f"c{i:03d}"} for i, case in enumerate(cases, 1)],
    }


def card_for(spec):
    fields = "、".join(spec["fields"])
    parent = "、".join(dict.fromkeys(c["parent_alpha"] for c in spec["cases"] if c.get("parent_alpha")))
    refinement_basis = ""
    if spec.get("refine_from"):
        refinement_basis = (
            f"- Alpha Machine 因子流水线精讲第 9–11、35–37 页。适用 USA/D1 批次 "
            f"{spec['source_batch']} 的 {spec['theme']}。保留父式对照、按机制剪枝，"
            "限制超换手仅补一个 decay 档，提交体检保留失败和待核原因。\n"
        )
    return (f"---\nbatch: {spec['tag']}\ncreated: {date.today()}\n---\n\n"
            "## 机制\n同一字段的截面水平与时序变化可能携带不同信号。"
            "分组与交易时机分别检验，以原表达式和相同设置作对照。\n\n"
            "## 否定条件\n完整的本批计划没有达到对应阶段质量线时，"
            "仅结束本批已测范围的研究。技术拒绝与无法核验单独保留。\n\n"
            "## 依据\n"
            "- field_selection.md 与 WORKFLOW.md：在 USA/D1 按本地 alphaCount 和覆盖"
            "选用字段，限制每次只加一个维度。\n"
            f"- stage1.py：USA {spec['universe']} 采用同批原式对照、分阶段筛选。\n"
            f"{refinement_basis}\n"
            f"## 覆盖计划\n字段分母：{len(spec['fields'])}；本批 {len(spec['cases'])} 条计划。"
            f"机制：{spec['theme']}。字段：{fields}。父 Alpha：{parent or '首轮原字段'}。\n")


def prepare(spec, reuse):
    card = ROOT / "10_research" / f"{spec['tag']}.md"
    path = ROOT / "20_batches" / f"{spec['tag']}.json"
    directory = ROOT / "30_runs" / f"wave_{spec['tag']}"
    if not card.exists():
        card.write_text(card_for(spec), encoding="utf-8")
    if path.exists() and runner.read_json(path) != spec:
        raise ValueError(f"{spec['tag']} 的冻结清单发生变化")
    if not path.exists():
        runner.save_json(path, spec)
    if all((directory / f).exists() for f in ("jobs.jsonl", "spec.json", "manifest.json")):
        return directory
    errors, _ = preflight(spec, check_dedupe=False)
    if errors:
        raise ValueError("；".join(errors))
    if any(field in wave.load_blacklist() for field in spec["fields"]):
        raise ValueError("黑名单已更新，本批需复核")
    wave.cmd_produce(argparse.Namespace(spec=path, require_knowledge=True, reuse_index=reuse))
    return directory


def next_stage(stage, cases, results):
    """Retain one parent per field and direction, then alter only the current layer."""
    positive, negative = {}, {}
    thresholds = (SECOND_ORDER_MIN if stage == "group" else
                  (TARGET["sharpe_min"], TARGET["fitness_min"]))
    lo, hi = TARGET["tvr_range"]
    for case in cases:
        result = results.get(case["tag"], {})
        sh, fit = result.get("sharpe"), result.get("fitness")
        if result.get("status") not in {"OK", "REUSED"} or sh is None or fit is None:
            continue
        turn = result.get("turnover")
        field = case["fields"][0]
        on_theme = turn is not None and lo <= turn <= hi
        score = (on_theme and stage == "timing", sh, fit)
        # 原式对照保留晋级资格，分组变体须达到二阶线。
        smin, fmin = thresholds
        if stage == "group" and case.get("control"):
            smin, fmin = TARGET["sharpe_min"], TARGET["fitness_min"]
        if sh >= smin and fit >= fmin:
            if field not in positive or score > positive[field][0]:
                positive[field] = (score, case, result)
        elif stage == "first" and sh <= -smin and fit <= -fmin:
            if field not in negative or (sh, fit) < negative[field][0]:
                negative[field] = ((sh, fit), case, result)

    def derive(parent, expr, mechanism, control=False):
        _, case, result = parent
        return {**case, "expr": expr, "mechanism": mechanism, "control": control,
                "parent_alpha": result["alpha"]}

    if stage == "first" and negative:
        controls = [derive(p, p[1]["expr"], "direction_control", True) for p in positive.values()]
        flips = [derive(p, f"-({p[1]['expr']})", "direction_flip") for p in negative.values()]
        return "direction", controls + flips
    if stage in {"first", "direction"}:
        variants = []
        for p in positive.values():
            expr = p[1]["expr"]
            variants.append(derive(p, expr, "group_control", True))
            variants.extend(derive(p, f"group_rank({expr},{g})", f"group_rank_{g}") for g in GROUPS)
        return "group", variants
    if stage == "group":
        variants = []
        for p in positive.values():
            expr = p[1]["expr"]
            variants.append(derive(p, expr, "timing_control", True))
            variants.extend(derive(p, f"trade_when({gate},{expr},-1)", "timing_volume")
                            for gate in GATES)
        return "timing", variants
    return "full", [derive(p, p[1]["expr"], "full_confirmation") for p in positive.values()]


def apply_resume_options(directory, args):
    """Apply an operator handoff only while holding the campaign lock."""
    options = runner.read_json(directory / "resume_options.json", {})
    slots = options.get("slots")
    if slots is not None:
        if type(slots) is not int or not 1 <= slots <= 8:
            raise ValueError("resume_options.json: slots must be between 1 and 8")
        args.slots = min(args.slots, slots)
        print(f"续跑槽位上限：{args.slots}", flush=True)

    handoff = options.get("defer_receipt")
    if not handoff:
        return
    batch = handoff["batch"]
    expected_prefix = f"wave_am_{args.name}_"
    if not re.fullmatch(re.escape(expected_prefix) + r"[0-9]{5}_[a-z]+", batch):
        raise ValueError("待核回执必须属于当前计划")
    batch_directory = ROOT / "30_runs" / batch
    journal = batch_directory / "receipt.json"
    state = runner.read_json(journal, {})
    expected = handoff["receipt"]
    if state != expected or state.get("phase") != "poll":
        return
    client = wave.BrainClient()
    client.login()
    response = client.s.get(state["url"], timeout=(7, 15), allow_redirects=False)
    if response.status_code != 404:
        print(f"原回执返回 HTTP {response.status_code}，保留原轮询", flush=True)
        return

    with (batch_directory / "jobs.jsonl").open(encoding="utf-8") as source:
        jobs = {row["job"]: row for row in map(json.loads, source)}
    results = wave._load_results(batch_directory)
    rows = [
        runner.record(jobs[job], "UNVERIFIED", sim=state["url"],
                      detail="回执 HTTP 404，平台历史未匹配，待人工核验，不重复投递")
        for job in state["jobs"]
        if results.get(job, {}).get("status") not in runner.FINAL
    ]
    archive = batch_directory / "receipt.deferred.json"
    previous = runner.read_json(archive)
    if previous is None:
        runner.save_json(archive, handoff)
    elif previous != handoff:
        raise ValueError("已有不同的待核回执存档")
    runner.append_results(batch_directory / "results.jsonl", rows)
    runner.save_json(journal, {"single_only": state.get("single_only", False)})
    print(f"旧回执已留档，{len(rows)} 条待核，本轮跳过", flush=True)


def drive(plan, directory, args):
    # Serialize Alpha Machine campaign state on this machine. BRAIN admits requests
    # from other runners independently, and each campaign keeps one group in flight.
    lock = wave.EngineLock(ROOT / "30_runs" / ".alpha_machine.lock")
    error = lock.acquire()
    if error:
        raise RuntimeError(error)
    try:
        plan_path = directory / "plan.json"
        previous = runner.read_json(plan_path)
        if previous is None:
            runner.save_json(plan_path, plan)
        elif previous != plan:
            raise ValueError("已有不同的冻结计划；使用原名续跑或另取计划名")
        apply_resume_options(directory, args)
        return run_plan(plan, directory, args, lock)
    finally:
        lock.release()


def refinement_plan(source):
    source_dir = ROOT / "30_runs" / f"alpha_machine_{source}"
    original = runner.read_json(source_dir / "plan.json")
    if original is None:
        raise ValueError(f"找不到来源计划 {source}")
    batches = []
    for i, batch in enumerate(original["batches"], 1):
        tag = f"am_{source}_{i:05d}_first"
        summary = runner.read_json(source_dir / f"{tag}.json")
        if not summary or not summary.get("valid"):
            continue
        w = ROOT / "30_runs" / f"wave_{tag}"
        spec = runner.read_json(w / "spec.json")
        rows = wave._load_results(w)
        if not spec or not rows:
            continue
        _, cases = next_refinement("first", spec["cases"],
                                   {row["tag"]: row for row in rows.values()}, original["settings"])
        if cases:
            selected = {case["fields"][0] for case in cases}
            batches.append({**batch, "source": tag, "initial_cases": cases,
                            "fields": [f for f in batch["fields"] if f["field"] in selected]})
    return {**original, "batches": batches, "refine_from": source}


def collect_source_receipt(path, lock, idle_timeout):
    """Finish a known source receipt before switching plans, without posting jobs."""
    spec = runner.read_json(path.parent / "spec.json")
    if not spec or runner.read_json(path, {}).get("phase") != "poll":
        print(f"来源作业回执未确认：{path}")
        return False
    start = time.monotonic()
    client = None
    while time.monotonic() - start < idle_timeout:
        lock.heartbeat()
        try:
            if client is None:
                candidate = wave.BrainClient()
                candidate.login()
                client = candidate
            state, detail = runner.step(client, path.parent, spec, slots=0)
            print(f"来源回执 {state} {detail}")
            if state == "progress":
                return True
        except (RequestException, RuntimeError) as exc:
            client = None
            print(f"来源回执稍后重试：{type(exc).__name__}")
        time.sleep(runner.POLL_SECONDS)
    print(f"保留来源在途回执：{path}")
    return False


def seed_metadata(batch, cases, results):
    """Use the existing level result as the turnover baseline for its settings."""
    catalog = ROOT / "foundation" / "field_meta.sqlite"
    if not catalog.is_file():
        return {}
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as db:
        fields = {}
        for field in batch["fields"]:
            name = field["field"]
            record = db.execute("""SELECT users, alphas, category, subcategory
                                   FROM field_meta WHERE region='USA' AND field=? AND dataset=?""",
                                (name, batch["dataset"])).fetchone()
            level = next((results.get(c["tag"], {}) for c in cases
                          if c["fields"][0] == name and c.get("mechanism") == "level"), {})
            fields[name] = {"dataset": batch["dataset"], "level_alpha": level.get("alpha"),
                            "level_turnover": level.get("turnover"),
                            **dict(zip(("users", "alpha_count", "category", "subcategory"),
                                       record or (None,) * 4))}
        return fields


def estimate_group_sc(client, cases, results, lock):
    """Estimate SC on a bounded shortlist against cached, verified USA OS peers."""
    shortlist = list(dict.fromkeys(row["alpha"] for _, row, _ in timing_parents(cases, results)))[:8]
    if not shortlist or not local_sc.CACHE.exists():
        return
    lock.heartbeat()
    url = f"{runner.API}/users/self/alphas?limit=100&offset=0&stage=OS&order=-dateSubmitted"
    page = runner.fetch(client, url) or {}
    cache = local_sc.load_cache()
    peers = {alpha["id"]: local_sc.to_returns(cache[alpha["id"]])
             for alpha in page.get("results", [])
             if alpha.get("id") in cache and (alpha.get("settings") or {}).get("region") == "USA"}
    if not peers:
        return
    estimates = {}
    for aid in shortlist:
        lock.heartbeat()
        data = (cache.get(aid) or local_sc.pnl_series(runner.fetch(
            client, f"{runner.API}/alphas/{aid}/recordsets/pnl") or {}))
        if not data:
            continue
        returns = local_sc.to_returns(data)
        values = [value for peer, series in peers.items() if peer != aid
                  if (value := local_sc.corr(returns, series)) is not None]
        if values:
            estimates[aid] = {"sc_estimate": max(values), "sc_comparisons": len(values)}
    for row in results.values():
        row.update(estimates.get(row.get("alpha"), {}))


def run_plan(plan, directory, args, lock):
    progress_path = directory / "progress.json"
    cursor = runner.read_json(progress_path, {"index": 0, "stage": "first"})
    owner = re.compile(rf"wave_am_{re.escape(args.name)}_\d+_[a-z]+")
    other_receipts = [p for p in (ROOT / "30_runs").glob("wave_am_*/receipt.json")
                      if not owner.fullmatch(p.parent.name)
                      and runner.read_json(p, {}).get("phase") in {"sending", "poll"}]
    source = plan.get("refine_from")
    if source and other_receipts:
        source_owner = re.compile(rf"wave_am_{re.escape(source)}_\d+_[a-z]+")
        if all(source_owner.fullmatch(p.parent.name) for p in other_receipts):
            for path in other_receipts:
                if not collect_source_receipt(path, lock, args.idle_timeout):
                    return 2
            other_receipts = []
    if other_receipts:
        raise RuntimeError(f"先续收另一计划的在途作业：{other_receipts[0]}")
    client = None
    reuse = wave._global_done_index()
    through_batch = getattr(args, "through_batch", None)
    stop_index = min(through_batch or len(plan["batches"]), len(plan["batches"]))
    while cursor["index"] < stop_index:
        lock.heartbeat()
        idx, stage = cursor["index"], cursor["stage"]
        batch = plan["batches"][idx]
        replay_source = plan.get("refine_from")
        refine = bool(replay_source or cursor.get("refinement"))
        if stage == "first" and replay_source:
            stage, cases = "expand", batch["initial_cases"]
        elif stage == "first":
            cases = make_cases([(r["dataset"], r["field"], r["type"], r["alphas"]) for r in batch["fields"]])
        else:
            cases = cursor["cases"]
        optimize = refine or stage == "first"
        spec = spec_for(args.name, idx + 1, stage, batch, cases, plan["partner"], plan["settings"], refine)
        if refine:
            spec.update(refine_from=replay_source or args.name,
                        source_batch=batch.get("source") or f"am_{args.name}_{idx + 1:05d}_first")
        tag = spec["tag"]
        print(f"[{idx + 1}/{len(plan['batches'])}] {tag} {batch['pool']} {batch['dataset']} {len(cases)} 条")
        try:
            wave_directory = prepare(spec, reuse)
        except (ValueError, SystemExit) as error:
            outcome = {"tag": tag, "stage": stage, "status": "preflight_failed", "reason": str(error)}
            runner.save_json(directory / f"{tag}.json", outcome)
            print(f"预检挂起：{error}")
            cursor = {"index": idx + 1, "stage": "first"}
            runner.save_json(progress_path, cursor)
            continue

        idle_since = time.monotonic()
        while True:
            lock.heartbeat()
            try:
                if client is None:
                    candidate = wave.BrainClient()
                    candidate.login()
                    client = candidate
                state, detail = runner.step(client, wave_directory, spec, args.slots)
            except (RequestException, RuntimeError) as error:
                client = None
                state, detail = "retry", type(error).__name__
            if state == "done":
                break
            print(f"  {state} {detail}")
            if state == "progress":
                idle_since = time.monotonic()
                continue
            if state == "uncertain" or (
                not getattr(args, "keep_waiting", False)
                and time.monotonic() - idle_since >= args.idle_timeout
            ):
                if optimize:
                    rows = wave._load_results(wave_directory)
                    by_case = {row["tag"]: row for row in rows.values()}
                    runner.save_json(directory / f"{tag}.json", {
                        "tag": tag, "stage": stage, "status": "paused",
                        "reason": detail, "planned": len(cases),
                        "field_coverage": refinement_coverage(stage, spec["cases"], by_case),
                    })
                print(f"保留续跑位置：{tag} / {wave_directory}")
                return 2
            time.sleep(runner.POLL_SECONDS)

        rows = wave._load_results(wave_directory)
        by_case = {row["tag"]: row for row in rows.values()}
        valid = [row for row in rows.values() if row["status"] in {"OK", "REUSED"}]
        for row in valid:
            hit = {k: row.get(k) for k in ("alpha", "sharpe", "fitness", "turnover")}
            if row["jobkey"] not in reuse or hit["turnover"] is not None:
                reuse[row["jobkey"]] = {**hit, "batch": wave_directory.name}
        outcome = {"tag": tag, "stage": stage, "planned": len(cases), "valid": len(valid),
                   "statuses": dict(Counter(r["status"] for r in rows.values()))}
        if stage == "group" and optimize and client is not None:
            try:
                estimate_group_sc(client, spec["cases"], by_case, lock)
            except (RequestException, RuntimeError, ValueError) as error:
                print(f"本地 SC 估算未完成：{type(error).__name__}")
        if stage == "first":
            outcome["field_metadata"] = seed_metadata(batch, spec["cases"], by_case)
        if stage in {"full", "decay"}:
            lo, hi = spec["target"]["tvr_range"]
            awaiting = [r for r in valid
                if r["sharpe"] >= SHARPE_MIN and r["fitness"] >= FITNESS_MIN
                and r.get("turnover") is not None and lo <= r["turnover"] <= hi]
            # 平台硬闸：margin(bp)/2Y/集中度/换手/多空平衡，且只认 FULL 读数。
            # 不接这道闸，QUICK 伪影会直接进候选（2026-11-21 教训：33/35 是 QUICK）。
            passed, rejected = [], []
            for row in awaiting:
                if client is None:
                    row["hard_ok"], row["hard_reason"] = None, "无活跃客户端，未核验"
                    if refine:
                        row["submission_review"] = submission_review(None)
                    passed.append(row)
                    continue
                ok, why, facts = wave._hard_gate(client, row["alpha"])
                if refine and not facts:
                    row.update(hard_ok=None, hard_reason=why,
                               submission_review=submission_review(None))
                    passed.append(row)
                    continue
                row.update({"hard_ok": ok, "hard_reason": why, "hard_facts": facts})
                if refine and ok:
                    try:
                        payload = runner.fetch(client, f"{runner.API}/alphas/{row['alpha']}/check")
                    except RuntimeError:
                        payload = None
                    row["submission_review"] = submission_review(payload)
                (passed if ok else rejected).append(row)
            runner.save_json(wave_directory / "seeds.json", passed)
            runner.save_json(wave_directory / "seeds_rejected.json", rejected)
            outcome["awaiting_checks"] = passed
            outcome["hard_rejected"] = rejected
            outcome["hard_reject_reasons"] = dict(
                Counter((r.get("hard_reason") or "").split("（")[0] for r in rejected))
            if rejected:
                print(f"  硬闸剔除 {len(rejected)} 条（见 seeds_rejected.json）")
            follow, children = (next_refinement(stage, spec["cases"], by_case, plan["settings"])
                                if refine else (None, []))
        elif optimize:
            follow, children = next_refinement(stage, spec["cases"], by_case, plan["settings"])
        else:
            follow, children = next_stage(stage, spec["cases"], by_case)
        blacklist = wave.load_blacklist()
        children = [case for case in children if blacklist.isdisjoint(case["fields"])]
        if optimize:
            outcome["field_coverage"] = refinement_coverage(
                stage, spec["cases"], by_case, children,
                outcome.get("awaiting_checks", []), outcome.get("hard_rejected", []))
            if stage == "first":
                outcome["refinement_seed_min"] = {"sharpe": SEED_MIN[0], "fitness": SEED_MIN[1]}
        print(f"  有效 {len(valid)}/{len(cases)}；后续作业 {len(children)}")
        runner.save_json(directory / f"{tag}.json", outcome)
        cursor = ({"index": idx, "stage": follow, "cases": children, "refinement": optimize} if children else
                  {"index": idx + 1, "stage": "first"})
        runner.save_json(progress_path, cursor)
    if stop_index < len(plan["batches"]):
        print(f"已到第 {stop_index} 批的停止位置，进度已保存")
    else:
        print(f"计划遍历结束，技术缺口与 FULL 待核记录见 {directory}")
    return 0


def screened_fields(source):
    runs = ROOT / "30_runs"
    if not (runs / f"alpha_machine_{source}" / "plan.json").is_file():
        raise ValueError(f"找不到已筛字段来源计划：{source}")
    screened = set()
    for directory in runs.glob(f"wave_am_{source}_[0-9]*_first"):
        spec = runner.read_json(directory / "spec.json", {})
        results = {row["tag"]: row for row in wave._load_results(directory).values()
                   if row.get("status") in {"OK", "REUSED"}}
        groups = defaultdict(list)
        for case in spec.get("cases", []):
            groups[case["fields"][0]].append(case["tag"])
        screened.update(field for field, tags in groups.items()
                        if all(tag in results for tag in tags))
    return screened


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="usa_d1_v1", help="同名续跑，换名建立新快照")
    parser.add_argument("--pools", nargs="+", choices=POOLS)
    parser.add_argument("--partner", choices=PARTNER_REGIONS)
    parser.add_argument("--dataset", action="append")
    parser.add_argument("--fields-per-batch", type=int, choices=range(1, 5))
    parser.add_argument("--limit-per-pool", type=int)
    parser.add_argument("--refine-from", help="只用指定计划已完成的一阶结果续优化，不重跑一阶")
    parser.add_argument("--skip-screened-from", help="新计划排除指定计划已有有效一阶结果的字段")
    parser.add_argument("--through-batch", type=int, help="完成指定序号批次的各阶段后停止")
    parser.add_argument("--keep-waiting", action="store_true", help="回执轮询或可重试错误持续等待")
    parser.add_argument("--slots", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--idle-timeout", type=int, default=900, help="连续无进展多久后保留回执暂停（秒）")
    parser.add_argument("--run", action="store_true", help="真正启动平台回测；省略时只预览")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,27}(?:_[a-z0-9-]+)*", args.name) or len(args.name) > 40:
        parser.error("计划名只用小写字母、数字、下划线或短横线，最多 40 字符")
    if args.refine_from and (args.refine_from == args.name or
                            not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", args.refine_from)):
        parser.error("续优化必须另取计划名，来源名只用小写字母、数字、下划线或短横线")
    if (args.limit_per_pool is not None and args.limit_per_pool < 1) or args.idle_timeout < 1:
        parser.error("数量和等待上限必须大于 0")
    if args.through_batch is not None and args.through_batch < 1:
        parser.error("停止批次序号必须大于 0")
    directory = ROOT / "30_runs" / f"alpha_machine_{args.name}"
    plan_path = directory / "plan.json"
    plan = runner.read_json(plan_path)
    supplied = {key: getattr(args, key) for key in
                ("pools", "partner", "dataset", "fields_per_batch", "limit_per_pool")
                if getattr(args, key) is not None}
    if args.refine_from and supplied:
        parser.error("续优化继承来源的选池和回测设置")
    if args.skip_screened_from and (args.refine_from or args.skip_screened_from == args.name or
                                   not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", args.skip_screened_from)):
        parser.error("已筛字段来源须为另一个有效计划名，只用于新筛选计划")
    if plan and args.skip_screened_from and plan.get("skip_screened_from") != args.skip_screened_from:
        parser.error("本计划已冻结，不能更换已筛字段来源")
    if plan and args.refine_from and plan.get("refine_from") != args.refine_from:
        parser.error("这个计划已冻结，不能更换续优化来源")
    if plan and any(value != plan["config"][key] for key, value in supplied.items()):
        parser.error("本计划已冻结；省略选池参数续跑，或换计划名")
    if not plan and args.refine_from:
        plan = refinement_plan(args.refine_from)
    if not plan:
        config = {"partner": "EUR", "pools": list(POOLS), "dataset": [], "fields_per_batch": 4,
                  "limit_per_pool": None, **supplied}
        screened = screened_fields(args.skip_screened_from) if args.skip_screened_from else ()
        batches, totals = field_plan(config["partner"], list(dict.fromkeys(config["pools"])),
                                     config["fields_per_batch"], config["dataset"],
                                     config["limit_per_pool"], previously_screened=screened)
        plan = {"config": config, "partner": config["partner"], "settings": BASE,
                "eligible": totals, "batches": batches}
        if args.skip_screened_from:
            plan["skip_screened_from"] = args.skip_screened_from
    initial = Counter()
    for batch in plan["batches"]:
        initial[batch["pool"]] += len(batch["fields"])
    print(f"USA/D1 {plan['settings']['universe']} | 配对参考 {plan['partner']} | "
          f"可选 {plan['eligible']} | 计划 {dict(initial)} | {len(plan['batches'])} 批")
    if plan.get("refine_from"):
        print(f"续优化来源 {plan['refine_from']} | {sum(len(b['initial_cases']) for b in plan['batches'])} 条算子对照与变体")
    for batch in plan["batches"][:8]:
        print(batch["pool"], batch["dataset"], ", ".join(r["field"] for r in batch["fields"]))
    if not args.run or not plan["batches"]:
        return 0
    directory.mkdir(parents=True, exist_ok=True)
    return drive(plan, directory, args)


if __name__ == "__main__":
    raise SystemExit(main())
