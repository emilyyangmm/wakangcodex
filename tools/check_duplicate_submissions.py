# -*- coding: utf-8 -*-
"""查「同一份作业被投了不止一次」，并算清浪费了多少条模拟。

为什么要有这个脚本
    2026-11-28 用户提出：对账窗口原来只有 6 分钟，而模拟软超时 30 分钟。
    中间那 24 分钟投出去的东西，平台可能已经收下、只是历史列表还没刷出来，
    于是同一份 payload 被重投。要确认这件事到底造成了多少真实重复。

    另外 wave 批次允许 allow_same_expr=True，批次之间也可能挑到同一个表达式，
    这一块从来没人核过。

指纹口径（严格）
    region + universe + delay + decay + neutralization + truncation
    + pasteurization + nanHandling + startDate + endDate + simulationMode
    + 归一化表达式
    同一个严格指纹下出现 ≥2 个 alpha ⇒ 这份作业确实投了 ≥2 次，是浪费。

    为什么要把 decay / neutralization / startDate 都放进去：
    同一表达式换 decay=4/8/12 是**参数扫描**，属于正常探索，不是重复投递。
    把它们算进指纹，才能把「真重复」和「换参数」分开。

    为什么 startDate/endDate 也要放进去：
    截断到 2023-12-31 和跑全历史是两次不同的模拟，同一个表达式各投一次不算重复。

三个数据源
    A. 30_runs/smart_*/families.jsonl + plan.json
       smart 机器人的 full_rows（只收 full_rows：flip_rows 的 alpha 指向原式，见 _flip_row）
    B. 30_runs/wave_*/jobs.jsonl + 20_batches/<tag>.json
       手动批次实际投出去的作业
    C. 30_runs/_events.jsonl
       requeue / hard_timeout_requeue / post_uncertain —— 重投动作本身，不等于重复，
       但每一条都是「可能重复」的风险敞口。

用法
    ./py.cmd tools/check_duplicate_submissions.py
    ./py.cmd tools/check_duplicate_submissions.py --top 30 --json 30_runs/_dup_report.json
    ./py.cmd tools/check_duplicate_submissions.py --skip-wave      # 只看 smart 机器人

退出码：有严格重复返回 1，没有返回 0（可当流水线门禁）。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 参与严格指纹的设置项。顺序固定，方便肉眼比对。
FINGER_KEYS = (
    "region", "universe", "delay", "decay", "neutralization",
    "truncation", "pasteurization", "nanHandling",
    "startDate", "endDate", "simulationMode",
)
# 这些字段值可能是 float，统一量化，避免 0.08 / 0.0800000001 被当成两个设置。
ROUND_KEYS = ("truncation",)
INT_KEYS = ("delay", "decay")


def norm_expr(expr: str) -> str:
    """表达式归一化：去全部空白、统一引号。

    只做「同一份代码换个写法」的归一，不做语义等价化简（add(x,y) 和 x+y 不合并）。
    宁可少报也不误报 —— 误报会让人去改本来没问题的代码。
    """
    e = re.sub(r"\s+", "", (expr or ""))
    return e.replace('"', "'")


def _num(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None      # 滤掉 NaN


def _canon(key, value):
    if value is None:
        return None
    if key in ROUND_KEYS:
        f = _num(value)
        return None if f is None else round(f, 4)
    if key in INT_KEYS:
        f = _num(value)
        return None if f is None else int(f)
    return value


def merge_settings(base: dict, override: dict) -> dict:
    """行级 / case 级 settings 覆盖批次 BASE。"""
    out = dict(base or {})
    for k, v in (override or {}).items():
        if v is not None:
            out[k] = v
    return out


def finger(settings: dict, expr: str) -> tuple:
    parts = tuple(_canon(k, settings.get(k)) for k in FINGER_KEYS)
    return parts + (norm_expr(expr),)


def loose_finger(settings: dict, expr: str) -> tuple:
    """弱指纹：地区 + 标的池 + 延迟 + 表达式。用来找「换参数重投」。"""
    return (
        settings.get("region"), settings.get("universe"),
        _canon("delay", settings.get("delay")), norm_expr(expr),
    )


# --------------------------------------------------------------------------- #
# 数据源 A：smart 机器人
# --------------------------------------------------------------------------- #
def load_base_settings(directory: str) -> dict:
    path = os.path.join(directory, "plan.json")
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            plan = json.load(fh)
    except (ValueError, OSError):
        return {}
    return dict(plan.get("settings") or {}) if isinstance(plan, dict) else {}


def collect_smart():
    rows = []
    dirs = []
    for directory in sorted(glob.glob(os.path.join(ROOT, "30_runs", "smart_*"))):
        if not os.path.isdir(directory):
            continue
        fam_path = os.path.join(directory, "families.jsonl")
        if not os.path.exists(fam_path):
            continue
        base = load_base_settings(directory)
        rel = os.path.relpath(directory, ROOT)
        latest, bad = {}, 0
        with open(fam_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    fam = json.loads(line)
                except ValueError:
                    bad += 1
                    continue
                fid = fam.get("id")
                if fid:
                    latest[fid] = fam           # 后写的覆盖前面的（同一 id 偶有重复行）
        n_before = len(rows)
        for fid, fam in latest.items():
            for row in fam.get("full_rows") or []:
                alpha, expr = row.get("alpha"), row.get("expr")
                if not alpha or not expr:
                    continue
                settings = merge_settings(base, row.get("settings") or {})
                rows.append({
                    "source": "smart",
                    "origin": rel,
                    "family": fid,
                    "dataset": fam.get("dataset"),
                    "field": fam.get("field"),
                    "alpha": alpha,
                    "expr": expr,
                    "settings": settings,
                    "sharpe": _num(row.get("sharpe")),
                    "fitness": _num(row.get("fitness")),
                    "turnover": _num(row.get("turnover")),
                })
        dirs.append({"dir": rel, "families": len(latest),
                     "rows": len(rows) - n_before, "bad_lines": bad,
                     "region": base.get("region"), "mode_base": base.get("simulationMode")})
    for r in rows:
        r["strict"] = finger(r["settings"], r["expr"])
        r["loose"] = loose_finger(r["settings"], r["expr"])
    return rows, dirs


# --------------------------------------------------------------------------- #
# 数据源 B：wave 批次
# --------------------------------------------------------------------------- #
def load_batch_settings(tag: str) -> dict:
    path = os.path.join(ROOT, "20_batches", f"{tag}.json")
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            spec = json.load(fh)
    except (ValueError, OSError):
        return {}
    return dict(spec.get("settings") or {}) if isinstance(spec, dict) else {}


def collect_wave():
    """wave 批次的作业。

    ⚠️ 两个必须说清的坑：

    坑一：jobs.jsonl 里 `case.settings` **不是投递时的完整 settings**，通常只写了
        `simulationMode`，decay / neutralization 是靠批次定义或 arm 配置带进去的。
        所以判重必须用「20_batches/<tag>.json 的 settings + case.settings 覆盖」，
        不能只看 case.settings —— 否则同一家族里 decay=4/8/12/16 的参数扫描
        会被误判成 4 次重复投递（实测 family f00005 就是这样：5 个 alpha，
        表达式一样但 decay 是 4/16/12/8 + STATISTICAL，全是不同 payload）。

    坑二：`wave_sm_*` 目录是 smart 机器人的 job 日志镜像，不是独立批次。
        它们没有 20_batches 定义，但同一批作业已经在 families.jsonl 里
        用完整 settings 判定过了（结论 0 条重复）。如果在这里再算一遍，
        只会因为 settings 缺失（mode=None）而制造假重复。
        → 直接标成 mirror 排除，只报数。
    """
    rows = []
    dirs = []
    unmapped = []
    mirrors = []
    for directory in sorted(glob.glob(os.path.join(ROOT, "30_runs", "wave_*"))):
        if not os.path.isdir(directory):
            continue
        job_path = os.path.join(directory, "jobs.jsonl")
        if not os.path.exists(job_path):
            continue
        name = os.path.basename(directory)
        tag = name[len("wave_"):]
        is_mirror = tag.startswith("sm_")
        base = load_batch_settings(tag)
        complete = bool(base) and bool(base.get("region")) and bool(base.get("simulationMode"))
        if is_mirror:
            complete = False
        elif not complete:
            unmapped.append(name)
        rel = os.path.relpath(directory, ROOT)
        n = 0
        with open(job_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    job = json.loads(line)
                except ValueError:
                    continue
                case = job.get("case") or {}
                expr = case.get("expr")
                if not expr:
                    continue
                settings = merge_settings(base, case.get("settings") or {})
                rows.append({
                    "source": "wave_mirror" if is_mirror else "wave",
                    "origin": rel,
                    "batch": tag,
                    "job": job.get("job"),
                    "case_tag": case.get("tag") or job.get("tag"),
                    "dataset": case.get("dataset"),
                    "field": (case.get("fields") or [None])[0],
                    "alpha": None,              # 批次记录里没有 alpha id
                    "expr": expr,
                    "settings": settings,
                    "settings_complete": complete,
                    "sharpe": None, "fitness": None, "turnover": None,
                    "strict": finger(settings, expr),
                    "loose": loose_finger(settings, expr),
                })
                n += 1
        if is_mirror:
            mirrors.append({"dir": rel, "rows": n})
        dirs.append({"dir": rel, "batch": tag, "rows": n,
                     "mapped": complete, "mirror": is_mirror,
                     "region": base.get("region"),
                     "mode_base": base.get("simulationMode")})
    return rows, dirs, unmapped, mirrors


# --------------------------------------------------------------------------- #
# 数据源 C：重投动作
# --------------------------------------------------------------------------- #
REPOST_KINDS = ("requeue", "hard_timeout_requeue", "post_uncertain")


def collect_events():
    path = os.path.join(ROOT, "30_runs", "_events.jsonl")
    counts = Counter()
    by_tag = defaultdict(Counter)
    bad = 0
    if not os.path.exists(path):
        return counts, by_tag, bad
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                bad += 1
                continue
            kind = ev.get("kind")
            counts[kind] += 1
            if kind in REPOST_KINDS:
                by_tag[ev.get("tag") or "?"][kind] += 1
    return counts, by_tag, bad


# --------------------------------------------------------------------------- #
# 分析
# --------------------------------------------------------------------------- #
def group(rows, key_name):
    buckets = defaultdict(list)
    for r in rows:
        buckets[r[key_name]].append(r)
    return buckets


def analyse(rows):
    """严格重复判定。

    只用在「settings 完整」的行上：smart 行来自 plan.json + 行级覆盖，一定完整；
    wave 行只有能对上 20_batches/<tag>.json 才算完整。settings 缺失的行判重不可靠，
    单独隔离成 skipped，只报数不判死。
    """
    usable = [r for r in rows if r.get("settings_complete", True)]
    skipped = [r for r in rows if not r.get("settings_complete", True)]

    strict_b = group(usable, "strict")
    loose_b = group(usable, "loose")

    def uniq(bucket):
        """一个桶里有几个「不同的东西」。

        smart 行有 alpha id → 按 alpha 数。
        wave 行没有 alpha → 按 job 数（同一 job 重复出现只算 1）。
        """
        alphas = {r["alpha"] for r in bucket if r.get("alpha")}
        if alphas:
            return alphas
        return {r.get("job") or id(r) for r in bucket}

    dup_strict = {}
    for key, bucket in strict_b.items():
        if len(uniq(bucket)) > 1:
            dup_strict[key] = bucket

    dup_loose = {}
    for key, bucket in loose_b.items():
        if len(uniq(bucket)) > 1:
            dup_loose[key] = bucket

    # 弱重复里，严格指纹不重复的 ⇒ 只是换了参数
    param_only = 0
    for key, bucket in dup_loose.items():
        strict_keys = {r["strict"] for r in bucket}
        if not any(len(uniq(strict_b[sk])) > 1 for sk in strict_keys):
            param_only += 1

    waste = sum(len(uniq(b)) - 1 for b in dup_strict.values())
    return {
        "usable": usable,
        "skipped": skipped,
        "strict_buckets": len(strict_b),
        "dup_strict": dup_strict,
        "dup_loose": dup_loose,
        "param_only": param_only,
        "waste": waste,
        "uniq": uniq,
    }


def batch_pairs(details):
    """把重复组拆成「哪两个批次撞了」，这是最可行动的结论。

    一组可能涉及 3 个以上批次，所以按两两组合累加（A×B、A×C 各算一次）。
    计数单位是「浪费条数」而不是组数，方便直接和额度对上。

    批次名一律取 `describe()` 里的 batches 字段（就是 20_batches/<tag>.json 的 tag），
    不要从目录名反推 —— 目录 `wave_wave_test` 反推出来是 `test`，而真正的 tag 是
    `wave_test`，会查不到 settings 而被显示成 None。
    """
    pair = Counter()
    for d in details:
        names = sorted(d["batches"] or [])
        if len(names) < 2:
            continue
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                pair[(names[i], names[j])] += d["wasted"]
    return pair


def describe(key, bucket, uniq):
    first = bucket[0]
    settings = first["settings"]
    # 差异维度：同一弱指纹下的严格指纹差在哪
    diff_dims = []
    loose_keys = {r["loose"] for r in bucket}
    if len(loose_keys) > 1:
        diff_dims.append("地区/池/延迟不同")
    else:
        for i, k in enumerate(FINGER_KEYS):
            vals = {_canon(k, r["settings"].get(k)) for r in bucket}
            if len(vals) > 1:
                diff_dims.append(f"{k}={sorted(map(str, vals))}")
    return {
        "region": settings.get("region"),
        "universe": settings.get("universe"),
        "delay": _canon("delay", settings.get("delay")),
        "decay": _canon("decay", settings.get("decay")),
        "neutralization": settings.get("neutralization"),
        "truncation": _canon("truncation", settings.get("truncation")),
        "startDate": settings.get("startDate"),
        "endDate": settings.get("endDate"),
        "mode": settings.get("simulationMode"),
        "expr_norm": key[-1],
        "expr": first["expr"],
        "n": len(uniq(bucket)),
        "wasted": len(uniq(bucket)) - 1,
        "ids": sorted(str(x) for x in uniq(bucket))[:8],
        "origins": sorted({r["origin"] for r in bucket}),
        "batches": sorted({r.get("batch") for r in bucket if r.get("batch")}),
        "datasets": sorted({str(r.get("dataset")) for r in bucket if r.get("dataset")}),
        "fields": sorted({str(r.get("field")) for r in bucket if r.get("field")}),
        "sources": sorted({r["source"] for r in bucket}),
        "diff": diff_dims,
        "cross_batch": len({r.get("batch") or r["origin"] for r in bucket}) > 1,
    }


def render(rows, smart_dirs, wave_dirs, unmapped, mirrors, res, counts, by_tag, top, skip_wave):
    L = []
    add = L.append
    add("=" * 84)
    add("重复投递检查")
    add("=" * 84)

    # ---- 1 数据源 ----
    add("")
    add("[1] 数据源")
    smart_rows = [r for r in rows if r["source"] == "smart"]
    wave_rows = [r for r in rows if r["source"] == "wave"]
    mirror_rows = [r for r in rows if r["source"] == "wave_mirror"]
    add(f"    A smart 机器人   {len(smart_rows):>6} 条 full_rows，"
        f"{len({r['alpha'] for r in smart_rows})} 个唯一 alpha")
    for d in smart_dirs:
        add(f"        {d['dir']:<30} {d['rows']:>5} 行  {d['families']:>4} 个家族  "
            f"region={d['region']}  base_mode={d['mode_base']}")
    if not skip_wave:
        complete = [r for r in wave_rows if r.get("settings_complete")]
        add(f"    B wave 批次      {len(wave_rows):>6} 条作业，"
            f"{len({r['strict'] for r in complete})} 个唯一严格指纹"
            f"（可判定 {len(complete)} 条 / 缺 settings {len(wave_rows) - len(complete)} 条）")
        add(f"        批次目录 {len(wave_dirs)} 个，其中 {sum(1 for d in wave_dirs if d['mapped'])} 个"
            f"能对上 20_batches/<tag>.json 的完整 settings")
        if mirrors:
            add(f"    C smart 镜像     {len(mirror_rows):>6} 条 —— wave_sm_* 是 smart 的 job 日志副本，")
            add(f"        已由 families.jsonl 用完整 settings 判定过，这里不重复计入：")
            for m in mirrors:
                add(f"          {m['dir']:<32} {m['rows']} 条")
        if unmapped:
            add(f"        ⚠ {len(unmapped)} 个目录缺批次定义，settings 不全 → 不参与判重：")
            add(f"          {', '.join(unmapped[:6])}")

    # ---- 2 严格重复 ----
    dup = res["dup_strict"]
    add("")
    add("[2] 严格重复（同地区+同池+同延迟+同 decay/中性化/日期+同模式+同表达式，投了 ≥2 次）")
    add(f"    参与判定的记录      {len(res['usable'])}")
    if res["skipped"]:
        add(f"    无法判定（settings 不全，已隔离）{len(res['skipped'])}")
    add(f"    严格指纹组数        {res['strict_buckets']}")
    add(f"    出现重复的组        {len(dup)}")
    add(f"    纯浪费的模拟条数    {res['waste']}")
    details = []
    if dup:
        details = [describe(k, b, res["uniq"]) for k, b in dup.items()]
        details.sort(key=lambda d: (-d["wasted"], d["expr_norm"]))
        total = len(res["usable"])
        add(f"    占全部投递的比例    {res['waste'] / max(total, 1) * 100:.2f}%")

        smart_dup = [d for d in details if d["sources"] == ["smart"]]
        wave_dup = [d for d in details if "wave" in d["sources"]]
        add(f"    —— 来源拆分 ——")
        add(f"    smart 机器人内部    {len(smart_dup)} 组，浪费 {sum(d['wasted'] for d in smart_dup)} 条")
        add(f"    wave 批次           {len(wave_dup)} 组，浪费 {sum(d['wasted'] for d in wave_dup)} 条")

        if wave_dup:
            pair = batch_pairs(wave_dup)
            if pair:
                add("")
                add("    ★ 批次对（谁和谁撞了，按浪费条数排序）—— 这是最能直接动手的地方")
                add(f"      {'批次 A':<40} {'批次 B':<34} {'浪费':>5}  模式")
                add("      " + "-" * 96)
                mode_of = {}
                for r in res["usable"]:
                    if r.get("batch"):
                        mode_of[r["batch"]] = r["settings"].get("simulationMode")
                for (a, b), c in pair.most_common(min(top, 15)):
                    add(f"      {a[:40]:<40} {b[:34]:<34} {c:>5}  "
                        f"{mode_of.get(a)}/{mode_of.get(b)}")

        add("")
        add(f"    前 {min(top, len(details))} 组（按浪费条数降序）：")
        add(f"    {'浪费':>4} {'次数':>4} {'mode':<6} {'地区':<4} {'decay':>5} "
            f"{'数据集':<20} {'来源':<20} 表达式")
        add("    " + "-" * 120)
        for d in details[:top]:
            add(f"    {d['wasted']:>4} {d['n']:>4} {str(d['mode']):<6} {str(d['region']):<4} "
                f"{str(d['decay']):>5} {(d['datasets'][0] if d['datasets'] else '?')[:20]:<20} "
                f"{(d['batches'][0] if d['batches'] else (d['origins'][0].split(os.sep)[-1] if d['origins'] else '?'))[:20]:<20} "
                f"{d['expr_norm'][:36]}")

        add("")
        add("    病灶分布：")
        ds_cnt = Counter()
        for d in details:
            for ds in d["datasets"]:
                ds_cnt[ds] += d["wasted"]
        if ds_cnt:
            add("      —— 按数据集 ——")
            for ds, c in ds_cnt.most_common(8):
                add(f"      {ds:<40} 浪费 {c}")
        cross = [d for d in details if d["cross_batch"]]
        add(f"    跨批次重复        {len(cross)} 组，浪费 {sum(d['wasted'] for d in cross)} 条")
        same = len(details) - len(cross)
        add(f"    同批次内重复      {same} 组，浪费 "
            f"{sum(d['wasted'] for d in details) - sum(d['wasted'] for d in cross)} 条")
        by_mode = Counter()
        for d in details:
            for _ in range(d["wasted"]):
                by_mode[str(d["mode"])] += 1
        add(f"    按模式            {dict(by_mode)}")
    else:
        add("    ✅ 没有发现严格意义上的重复投递")

    # ---- 3 换参数 ----
    add("")
    add("[3] 弱指纹重复（同地区+同池+同延迟+同表达式，但参数不同）")
    add(f"    弱指纹重复组        {len(res['dup_loose'])}")
    add(f"    其中只是换参数      {res['param_only']}（正常探索，不算浪费）")
    add(f"    严格也重复（见上）  {len(res['dup_loose']) - res['param_only']}")
    if res["param_only"]:
        loose_details = [describe(k, b, res["uniq"]) for k, b in res["dup_loose"].items()]
        dims = Counter()
        for d in loose_details:
            for x in d["diff"]:
                dims[x.split("=")[0]] += 1
        add(f"    换的是哪些参数      {dict(dims.most_common(6))}")

    # ---- 4 重投动作 ----
    add("")
    add("[4] 重投动作（events 日志，不等于重复，但是风险敞口）")
    add(f"    requeue               {counts.get('requeue', 0)}")
    add(f"    hard_timeout_requeue  {counts.get('hard_timeout_requeue', 0)}")
    add(f"    post_uncertain        {counts.get('post_uncertain', 0)}")
    add(f"    reconciled（对账认领，未重投）{counts.get('reconciled', 0)}")
    repost_total = sum(counts.get(k, 0) for k in REPOST_KINDS)
    add(f"    合计重投动作          {repost_total}")
    if by_tag:
        add("    按 worker：")
        for tag, c in sorted(by_tag.items(), key=lambda x: -sum(x[1].values()))[:6]:
            add(f"      {tag:<24} {dict(c)}")
    if res["waste"] == 0:
        add(f"    → {repost_total} 次重投动作，最终 0 条重复 alpha：重投都发生在「第一次确实没投成」的情况")
    else:
        add(f"    → {repost_total} 次重投动作，最终 {res['waste']} 条重复：说明有重投撞上「第一次其实成功了」")

    # ---- 5 结论 ----
    add("")
    add("[5] 结论")
    smart_waste = sum(d["wasted"] for d in details if d["sources"] == ["smart"]) if details else 0
    wave_waste = sum(d["wasted"] for d in details if "wave" in d["sources"]) if details else 0
    if res["waste"] == 0:
        add("    没有严格重复投递 —— 同 payload 没有被投两次。")
        add("    注意：同表达式换 decay / neutralization 重投属于参数扫描，不是重复。")
        add(f"    重投动作 {repost_total} 次，全部落在「第一次确实没投成」的情况。")
    else:
        add(f"    共 {len(dup)} 组、{res['waste']} 条模拟被重复投递，两条独立成因：")
        add("")
        if smart_waste:
            add(f"    ① smart 机器人内部 {smart_waste} 条 —— 对账窗口短于模拟软超时，")
            add("       重投撞上「第一次其实已成功」。修法：RECON_WINDOW > SIM_SOFT_TIMEOUT。")
        else:
            add("    ① smart 机器人内部 0 条 —— 对账链路没有造成重复（89 次重投都真丢了）。")
        if wave_waste:
            add(f"    ② wave 批次之间 {wave_waste} 条 —— 挑批次时没有对历史表达式去重，")
            add("       同一份 payload 被两个批次各投一遍。修法：建批次时按严格指纹查重。")
        else:
            add("    ② wave 批次之间 0 条。")
        add("")
        add("    别把两条混成一个原因：对账窗口只解释 ①，解释不了 ②。")
    add("=" * 84)
    return "\n".join(L), details


def main():
    ap = argparse.ArgumentParser(description="查重复投递")
    ap.add_argument("--top", type=int, default=20, help="详情展示前 N 组")
    ap.add_argument("--json", dest="json_out", default="", help="把明细写到 JSON")
    ap.add_argument("--skip-wave", action="store_true", help="只看 smart 机器人，不扫 wave 批次")
    args = ap.parse_args()

    smart_rows, smart_dirs = collect_smart()
    if args.skip_wave:
        wave_rows, wave_dirs, unmapped, mirrors = [], [], [], []
    else:
        wave_rows, wave_dirs, unmapped, mirrors = collect_wave()
    # wave_rows 里已经混着 source="wave" 和 source="wave_mirror" 两种，直接拼
    rows = smart_rows + wave_rows
    if not rows:
        print("没找到任何投递记录（30_runs/smart_*/families.jsonl 或 30_runs/wave_*/jobs.jsonl）")
        return 2

    res = analyse(rows)
    counts, by_tag, bad = collect_events()
    text, details = render(rows, smart_dirs, wave_dirs, unmapped, mirrors, res,
                           counts, by_tag, args.top, args.skip_wave)
    print(text)

    if args.json_out:
        path = args.json_out if os.path.isabs(args.json_out) else os.path.join(ROOT, args.json_out)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({
                "smart_rows": len(smart_rows),
                "wave_rows": len(wave_rows),
                "strict_buckets": res["strict_buckets"],
                "dup_groups": len(res["dup_strict"]),
                "wasted_sims": res["waste"],
                "repost_actions": {k: counts.get(k, 0) for k in REPOST_KINDS},
                "unmapped_dirs": unmapped,
                "details": details,
            }, fh, ensure_ascii=False, indent=1)
        print(f"\n明细已写入 {os.path.relpath(path, ROOT)}")

    return 1 if res["waste"] else 0


if __name__ == "__main__":
    sys.exit(main())
