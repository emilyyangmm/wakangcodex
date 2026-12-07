"""Bounded follow-ups for existing Alpha Machine seeds."""
from collections import defaultdict
import json
import re

from gates import SECOND_ORDER_MIN, SHARPE_MIN, FITNESS_MIN, PLATFORM
from stage1 import TARGET, wrap

SEED_MIN = (1.2, 0.6)
KEEP = 5
GROUPS = (
    "market", "sector", "industry", "subindustry",
    "bucket(rank(cap),range='0.1, 1, 0.1')",
    "bucket(rank(assets),range='0.1, 1, 0.1')",
    "bucket(group_rank(cap,sector),range='0.1, 1, 0.1')",
    "bucket(group_rank(assets,sector),range='0.1, 1, 0.1')",
    "bucket(rank(ts_std_dev(returns,20)),range='0.1, 1, 0.1')",
    "bucket(rank(close*volume),range='0.1, 1, 0.1')",
)
USA_GROUPS = (
    "pv13_h_min2_3000_sector", "pv13_r2_min2_3000_sector",
    "pv13_h_min2_focused_pureplay_3000_sector", "pv13_hierarchy23_sector",
)
GROUP_OPS = ("group_rank", "group_zscore")
TIMING = (
    "ts_arg_max(volume,5) == 0",
    "ts_corr(close,volume,20) < 0",
    "ts_corr(close,volume,5) < 0",
    "ts_mean(volume,10) > ts_mean(volume,60)",
    "group_rank(ts_std_dev(returns,60),sector) > 0.7",
    "ts_zscore(returns,60) > 2",
    "ts_arg_min(volume,5) > 3",
    "ts_std_dev(returns,5) > ts_std_dev(returns,20)",
    "ts_arg_max(close,5) == 0",
    "ts_arg_max(close,20) == 0",
    *(f"ts_corr(close,volume,{window}) > {cutoff}"
      for window in (5, 20) for cutoff in (0, 0.3, 0.5)),
    *(f"ts_regression(returns,{{signal}},{window},lag=0,rettype=2) > 0"
      for window in (5, 20)),
    *(f"ts_regression(returns,ts_step({window}),{window},lag=0,rettype=2) > 0"
      for window in (20, 5)),
)
TIMING_EXITS = ("-1", "abs(returns) > 0.1")
PROBE_PARENTS = 8
DEPTH_PARENTS = 2


def eligible(row, minimum, *, signed=False):
    if row.get("status") not in {"OK", "REUSED"} or not row.get("alpha"):
        return False
    sh, fit = row.get("sharpe"), row.get("fitness")
    if sh is None or fit is None:
        return False
    s, f = minimum
    return (sh >= s and fit >= f) or (signed and sh <= -s and fit <= -f)


def decay_step(decay, turnover):
    """Apply the deck's turnover feedback once."""
    for threshold, multiplier, offset in (
        (0.7, 4, 0), (0.6, 3, 3), (0.5, 3, 0), (0.4, 2, 0),
        (0.35, 1, 4), (0.30, 1, 2),
    ):
        if turnover > threshold:
            return decay * multiplier + offset
    return decay


def turnover_distance(turnover):
    lo, hi = TARGET["tvr_range"]
    return max(lo - turnover, turnover - hi, 0) if turnover is not None else float("inf")


def pareto(items):
    def score(item):
        row = item[1]
        return abs(row["sharpe"]), abs(row["fitness"]), -turnover_distance(row.get("turnover"))

    scores = [score(item) for item in items]
    return [item for i, item in enumerate(items) if not any(
        all(a >= b for a, b in zip(other, scores[i])) and other != scores[i] for other in scores)]


def parents(cases, results, minimum, limit, *, signed=False, theme=False):
    by_field = defaultdict(list)
    for case in cases:
        result = results.get(case["tag"], {})
        if eligible(result, minimum, signed=signed):
            by_field[case["fields"][0]].append((case, result))
    for items in by_field.values():
        def priority(item):
            result = item[1]
            return (theme and -turnover_distance(result.get("turnover")),
                    abs(result["fitness"]), abs(result["sharpe"]))
        if theme:
            items = pareto(items)
        items.sort(key=priority, reverse=True)
        seen = set()
        for case, result in items:
            family = case.get("family") or case.get("mechanism") or case["tag"]
            if family in seen:
                continue
            seen.add(family)
            yield case, result, family
            if len(seen) == limit:
                break


def variant(parent, expr, mechanism, *, family=None, **extra):
    case, result, base_family = parent
    return {**case, "expr": expr, "mechanism": mechanism, "family": family or base_family,
            "parent_alpha": result["alpha"], **extra}


def timing_parents(cases, results, limit=PROBE_PARENTS):
    """Probe the frontier across structures, including near-band lower-Fitness seeds."""
    fields = defaultdict(list)
    for case in cases:
        row = results.get(case["tag"], {})
        near = turnover_distance(row.get("turnover")) <= .05
        if eligible(row, SEED_MIN if near else SECOND_ORDER_MIN):
            fields[case["fields"][0]].append((case, row))
    for items in fields.values():
        front = pareto(items)
        front.sort(key=lambda item: (
            (item[1].get("sc_estimate") or 0) > PLATFORM["SC"],
            turnover_distance(item[1].get("turnover")), -item[1]["fitness"],
            -item[1]["sharpe"], bool(item[0].get("control")),
        ))
        seen = set()
        for case, row in front:
            family = (case.get("family"), case.get("group_operator"), case.get("grouping"),
                      bool(case.get("control")))
            if family in seen:
                continue
            seen.add(family)
            yield case, row, case.get("family") or case["tag"]
            if len(seen) == limit:
                break


def probe_variants(parent, settings):
    case, row, _ = parent
    expr = case["expr"]
    overrides = case.get("settings") or {}
    base_decay = overrides.get("decay", settings.get("decay", 4))
    baseline = {k: row.get(k) for k in ("sharpe", "fitness", "turnover", "sc_estimate")}
    common = {"probe_baseline": baseline}
    yield variant(parent, expr, "probe_control", control=True, **common)
    lo, hi = TARGET["tvr_range"]
    turnover = row.get("turnover")
    high = turnover is not None and turnover > hi
    low = turnover is not None and turnover < lo
    decays = (max(0, base_decay - 2), max(0, base_decay - 4)) if low else (
        base_decay + 2, max(base_decay + 4, decay_step(base_decay, turnover) if high else 0))
    for decay in dict.fromkeys(decays):
        if decay != base_decay:
            yield variant(parent, expr, f"probe_decay_{decay}",
                          settings={**overrides, "decay": decay}, control=False, **common)
    for window in (90, 180):
        changed = re.sub(r"(ts_backfill\((?:vec_avg\(\w+\)|\w+),)\s*120(?=\))",
                         rf"\g<1>{window}", expr, count=1)
        if changed != expr:
            yield variant(parent, changed, f"probe_backfill_{window}", control=False, **common)
    gate = TIMING[3]
    yield variant(parent, f"trade_when({gate},{expr},-1)", "probe_gate",
                  entry_condition=gate, exit_condition="-1", ungated_expr=expr,
                  control=False, **common)


def probe_metrics(case, row):
    base = case.get("probe_baseline") or {}
    if not eligible(row, (0, 0)) or row.get("turnover") is None or base.get("turnover") is None:
        return {}
    movement = turnover_distance(base["turnover"]) - turnover_distance(row["turnover"])
    loss = base["fitness"] - row["fitness"]
    return {"distance_improvement": movement, "fitness_loss": loss,
            "loss_per_10pp": loss / movement * .10 if movement > 0 else None}


def probe_parents(cases, results):
    best = defaultdict(list)
    for case in cases:
        row = results.get(case["tag"], {})
        metrics = probe_metrics(case, row)
        if not metrics:
            continue
        distance = turnover_distance(row.get("turnover"))
        slope = metrics["loss_per_10pp"]
        if not (distance == 0 and eligible(row, SECOND_ORDER_MIN) or
                eligible(row, SEED_MIN) and distance <= .15 and slope is not None
                and row["fitness"] - max(0, slope) * distance / .10 >= SECOND_ORDER_MIN[1]):
            continue
        best[case["fields"][0]].append((case, row))
    for items in best.values():
        ranked = pareto(items)
        ranked.sort(key=lambda p: (
            (p[0]["probe_baseline"].get("sc_estimate") or 0) > PLATFORM["SC"],
            turnover_distance(p[1]["turnover"]), -p[1]["fitness"], -p[1]["sharpe"]))
        seen = set()
        for case, row in ranked:
            if case["parent_alpha"] in seen:
                continue
            seen.add(case["parent_alpha"])
            yield case, row, case.get("family") or case["tag"]
            if len(seen) == DEPTH_PARENTS:
                break


def next_refinement(stage, cases, results, settings):
    if stage == "first":
        picked = list(parents(cases, results, SEED_MIN, KEEP, signed=True, theme=True))
        variants = []
        expanded = set()
        for parent in picked:
            case, result, family = parent
            field = case["fields"][0]
            expr = case["expr"]
            variants.append(variant(parent, expr if result["sharpe"] > 0 else f"-({expr})",
                                    "expanded_baseline", control=True))
            if field in expanded:
                continue
            expanded.add(field)
            base = wrap(f"vec_avg({field})" if case.get("field_type") == "VECTOR" else field)
            for op, window in (("ts_zscore", 22), ("ts_zscore", 66), ("ts_scale", 22)):
                candidate = f"{op}({base},{window})"
                if result["sharpe"] < 0:
                    candidate = f"-({candidate})"
                variants.append(variant(parent, candidate, f"{op}_{window}", family=op,
                                        control=False))
        return "expand", variants

    if stage == "expand":
        output = []
        for p in parents(cases, results, SEED_MIN, 2, theme=True):
            expr = p[0]["expr"]
            output.append(variant(p, expr, "group_control", control=True))
            for op in GROUP_OPS:
                for i, group in enumerate((*GROUPS, *USA_GROUPS), 1):
                    argument = group if group in GROUPS[:4] else f"densify({group})"
                    output.append(variant(p, f"{op}({expr},{argument})", f"{op}_{i}",
                                          control=False, group_operator=op, grouping=group,
                                          auxiliary_group=group if group in USA_GROUPS else None))
        return "group", output

    if stage == "group":
        return "probe", [trial for p in timing_parents(cases, results)
                         for trial in probe_variants(p, settings)]

    if stage == "probe":
        output = []
        selected = list(probe_parents(cases, results))
        for p in selected:
            root = p[0]["parent_alpha"]
            output.append(variant(p, p[0]["expr"], "timing_control",
                                  control=True, probe_root_alpha=root))
            if (turnover_distance(p[1].get("turnover")) == 0
                    and eligible(p[1], (SHARPE_MIN, FITNESS_MIN))):
                continue
            expr = p[0].get("ungated_expr", p[0]["expr"])
            for i, gate in enumerate(TIMING, 1):
                condition = gate.format(signal=expr)
                for j, exit_event in enumerate(TIMING_EXITS, 1):
                    if condition == p[0].get("entry_condition") and exit_event == p[0].get("exit_condition"):
                        continue
                    output.append(variant(p, f"trade_when({condition},{expr},{exit_event})",
                                          f"timing_{i}_{j}", control=False,
                                          entry_condition=condition, exit_condition=exit_event,
                                          probe_root_alpha=root))
        direct = [c for c in cases if turnover_distance(results.get(c["tag"], {}).get("turnover")) == 0]
        carried = {row["alpha"] for _, row, _ in selected}
        output.extend(variant(p, p[0]["expr"], "timing_control", control=True,
                              probe_root_alpha=p[0]["parent_alpha"])
                      for p in parents(direct, results, (SHARPE_MIN, FITNESS_MIN), 3, theme=True)
                      if p[1]["alpha"] not in carried)
        return "timing", output

    if stage == "timing":
        # Prefer theme-range candidates while retaining the best bare expression per field
        # as a full-mode comparison if it passed the second-order quality floor.
        candidates = list(parents(cases, results, SECOND_ORDER_MIN, 3, theme=True))
        candidates += list(parents([c for c in cases if c.get("control")],
                                   results, SECOND_ORDER_MIN, 1))
        unique = {(p[0]["expr"], json.dumps(p[0].get("settings") or {}, sort_keys=True)): p
                  for p in candidates}
        return "full", [variant(p, p[0]["expr"], "full_confirmation") for p in unique.values()]

    if stage == "full":
        output = []
        high = TARGET["tvr_range"][1]
        excessive = [c for c in cases if (results.get(c["tag"], {}).get("turnover") or 0) > high]
        for p in parents(excessive, results, (SHARPE_MIN, FITNESS_MIN), 1):
            case, result, _ = p
            overrides = case.get("settings") or {}
            before = overrides.get("decay", settings["decay"])
            after = decay_step(before, result["turnover"])
            if after != before:
                output.append(variant(p, case["expr"], "decay_feedback",
                                      settings={**overrides, "decay": after}, control=False))
        return "decay", output
    return None, []


def submission_review(payload):
    """Preserve pending/error evidence without labelling it as a strategy failure."""
    checks = ((payload or {}).get("is") or {}).get("checks") or []
    by_name = {c.get("name"): c for c in checks if c.get("name")}
    required = {"SELF_CORRELATION", "PROD_CORRELATION"}
    fails = sorted(n for n, c in by_name.items() if c.get("result") == "FAIL")
    unresolved = sorted(required.difference(by_name) |
                        {n for n, c in by_name.items()
                         if c.get("result") in {"PENDING", "ERROR"} or
                         n in required and c.get("result") != "PASS"})
    theme = [c for c in checks if "THEME" in (c.get("name") or "")]
    return {"status": "FAIL" if fails else "PENDING" if unresolved else "CHECKS_PASS",
            "fails": fails, "unresolved": unresolved,
            "correlation": {n: by_name[n] for n in sorted(required & by_name.keys())},
            "theme_checks": theme}


def refinement_coverage(stage, cases, results, children=(), reviewed=(), rejected=()):
    """Record what was tested and why a seed needs another pass or a review."""
    follow_fields = {case["fields"][0] for case in children}
    promoted = {case.get("parent_alpha") for case in children}
    checked = {row["tag"]: row for row in (*reviewed, *rejected)}
    fields = defaultdict(list)
    for case in cases:
        fields[case["fields"][0]].append(case)
    report = {}
    for field, items in fields.items():
        trials = []
        for case in items:
            tag = case["tag"]
            row = results.get(tag, {})
            trials.append({"mechanism": case["mechanism"], "expr": case["expr"],
                           "family": case.get("family") or case["mechanism"],
                           "parent_alpha": case.get("parent_alpha"),
                           "control": bool(case.get("control")),
                           **{k: case[k] for k in ("group_operator", "grouping", "entry_condition",
                                                   "exit_condition") if k in case},
                           "settings_override": case.get("settings", {}),
                           "sc_estimate": row.get("sc_estimate"),
                           "sc_comparisons": row.get("sc_comparisons"),
                           "probe_response": probe_metrics(case, row) if stage == "probe" else None,
                           **{k: row.get(k) for k in ("status", "alpha", "sharpe", "fitness", "turnover")},
                           "submission_status": checked.get(tag, {}).get("submission_review", {}).get("status"),
                           "hard_reason": checked.get(tag, {}).get("hard_reason") or None})
        gaps = [t["mechanism"] for t in trials if t["status"] not in {"OK", "REUSED"}]
        submission = {t["submission_status"] for t in trials}
        if "CHECKS_PASS" in submission:
            disposition = "PLATFORM_CHECKS_PASS"
        elif "PENDING" in submission:
            disposition = "PLATFORM_CHECK_PENDING"
        elif field in follow_fields:
            disposition = "FOLLOW_UP_PLANNED"
        elif gaps:
            disposition = "INCOMPLETE_EVIDENCE"
        else:
            disposition = "TESTED_SCOPE_EXHAUSTED"
        by_parent = defaultdict(list)
        for trial in trials:
            by_parent[trial["parent_alpha"]].append(trial)
        report[field] = {"stage": stage, "status": disposition, "trials": trials,
                         "coverage_gaps": gaps, "planned": len(trials),
                         "verified": len(trials) - len(gaps),
                         "parent_coverage": [
                             {"alpha": parent, "planned": len(items),
                              "verified": sum(t["status"] in {"OK", "REUSED"} for t in items)}
                             for parent, items in by_parent.items()
                         ]}
        if stage == "group":
            report[field]["qualified_not_promoted"] = list(dict.fromkeys(
                results[c["tag"]]["alpha"] for c in items
                if eligible(results.get(c["tag"], {}), SECOND_ORDER_MIN)
                and results[c["tag"]]["alpha"] not in promoted
            ))
            report[field]["unprobed_frontier"] = [
                p[1]["alpha"] for p in timing_parents(items, results, limit=len(items))
                if p[1]["alpha"] not in promoted
            ]
        if stage == "probe":
            next_cases = [c for c in children if c["fields"][0] == field]
            deepened = {c.get("probe_root_alpha") for c in next_cases if not c.get("control")}
            carried = {c.get("probe_root_alpha") for c in next_cases}
            report[field]["probe_decisions"] = [
                {"alpha": parent, "status": (
                    "TIMING_PLANNED" if parent in deepened else
                    "CONTROL_RETAINED" if parent in carried else
                    "INCOMPLETE_EVIDENCE" if any(t["status"] not in {"OK", "REUSED"}
                                                 for t in items) else
                    "NOT_SELECTED_FOR_DEPTH")}
                for parent, items in by_parent.items()
            ]
    return report
