# -*- coding: utf-8 -*-
"""批次执行器：读 20_batches/<tag>.json → 预检 → 提交 → 收数 → 判定 → 落台账。

设计原则
    - 批次是**数据**（json），这个文件不含任何具体表达式
    - 一步一个产物：ids.json / results.json / checks.json / ledger.jsonl
    - 崩在任何一步，已创建的 alpha_id 都已落盘，不会盲目重跑烧配额
    - 阈值与判定全部走 foundation/{gates,channels}.py

用法
    python tools/run.py 20_batches/us30_a.json                 # 只预检（默认）
    python tools/run.py 20_batches/us30_a.json --submit        # 预检通过才真发
    python tools/run.py 20_batches/us30_a.json --submit --no-check   # 跳过联网查重
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "foundation"))
sys.path.insert(0, str(ROOT / "tools"))

import channels  # noqa: E402
import gates  # noqa: E402
from jobkey import key_of_case  # noqa: E402  作业键唯一权威（见 history_keys 注释）

IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# 表达式里允许直接出现的常量字段（pv1 基础量），不需要在 spec 里声明
BUILTIN_FIELDS = {"returns", "volume", "cap", "close", "open", "high", "low", "vwap",
                  "adv20", "assets", "market", "sector", "industry", "subindustry",
                  "country", "exchange", "currency",
                  # 布尔字面量：`add(x,y,filter=true)` 里的 true 会被 IDENT 抓成字段名，
                  # 但它不是字段（2026-11-27 加，否则含 filter=true 的批次预检必挂）
                  "true", "false"}


def _norm_expr(expr: str) -> str:
    """表达式归一化：去空白、统一引号。用于把平台回执认领回提交时的 tag。"""
    return re.sub(r"\s+", "", (expr or "")).replace('"', "'")


def _ops_catalog() -> set[str]:
    p = ROOT / "foundation" / "operators.json"
    return {o["name"] for o in json.loads(p.read_text(encoding="utf-8"))}


def _fields_db():
    import sqlite3
    con = sqlite3.connect(ROOT / "foundation" / "fields.sqlite")
    return con


def _call_args(expr: str, name: str) -> set[str]:
    """取出 `name(...)` 括号内出现的所有标识符（支持嵌套括号）。"""
    out: set[str] = set()
    for m in re.finditer(rf"\b{name}\s*\(", expr):
        i = m.end() - 1
        depth = 0
        for j in range(i, len(expr)):
            if expr[j] == "(":
                depth += 1
            elif expr[j] == ")":
                depth -= 1
                if depth == 0:
                    out |= set(IDENT.findall(expr[i + 1:j]))
                    break
    return out


def _group_fields(expr: str) -> set[str]:
    """只当分组参数用的字段（densify(...) / bucket(...) 内），不算信号腿。

    这样 `group_rank(F, densify(pv13_2l_scibr))` 不会被误判成「混数据集」，
    而 `0.7*group_rank(A) + 0.3*group_rank(B)`（A、B 不同数据集）会被拦住。
    """
    g = _call_args(expr, "densify") | _call_args(expr, "bucket")
    return g - _ops_catalog() - BUILTIN_FIELDS


def _research_card_errors(spec: dict) -> list[str]:
    """硬闸门：没有研究卡就不许跑（README 七步循环第 1 步）。

    为什么要有这条：2026-11-14 一天跑了十几个批次、一张卡没写，
    research_id 全是编的。文字规则拦不住，只能靠代码拦。
    """
    rid = (spec.get("research_id") or "").strip()
    if not rid:
        return ["缺少 research_id：必须先写研究卡（README 第 1 步）"]
    p = ROOT / "10_research" / f"{rid}.md"
    if not p.exists():
        return [f"研究卡不存在：10_research/{rid}.md —— 先写卡，再写表达式"]

    txt = p.read_text(encoding="utf-8")
    errs: list[str] = []

    def _section(keyword: str) -> str:
        m = re.search(rf"#+[^\n]*{keyword}[^\n]*\n(.*?)(?=\n#|\Z)", txt, re.S)
        return m.group(1) if m else ""

    def _solid(s: str) -> int:
        return len(re.sub(r"[\s#>*\-|`]", "", s))

    if _solid(_section("机制")) < 20:
        errs.append(f"研究卡 {rid}：「机制」段为空或过短（至少写一句能被反驳的话）")
    if _solid(_section("否定条件")) < 20:
        errs.append(f"研究卡 {rid}：「否定条件」段为空或过短（跑前写死，跑后不许改）")

    # 一张卡只能对本研究下的批次：front-matter 的 batch 可写多个 tag（逗号分隔），
    # 但不许被无关批次复用。
    want = re.search(r"^batch:\s*(.+)$", txt, re.M)
    tag = (spec.get("tag") or "").strip()
    if not want:
        errs.append(f"研究卡 {rid} 缺少 `batch:` 字段（front-matter 写批次 tag）")
    else:
        allowed = {t.strip() for t in re.split(r"[,，\s]+", want.group(1)) if t.strip()}
        if tag and tag not in allowed:
            errs.append(f"研究卡 {rid} 属于批次 {sorted(allowed)}，与本次 {tag} 不一致"
                        f"（一张卡不能复用给无关批次；同一研究的多轮可写进 batch 列表）")
    return errs


def parse_expr(expr: str) -> dict:
    """把表达式拆成 operators / fields / 局部变量。用于预检，不做求值。"""
    ops_cat = _ops_catalog()
    # 去掉字符串字面量与具名参数（range='0,0.1'、std=4）
    body = re.sub(r"'[^']*'", "''", expr)
    calls = set(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", body))
    assigns = set(re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)", body))
    identifiers = set(IDENT.findall(body))

    operators = calls & ops_cat
    unknown_calls = calls - ops_cat
    fields = identifiers - calls - assigns - BUILTIN_FIELDS - ops_cat
    return {"operators": sorted(operators), "unknown_calls": sorted(unknown_calls),
            "fields": sorted(fields), "vars": sorted(assigns)}


def _batch_spec(tag: str) -> dict:
    p = ROOT / "20_batches" / f"{tag}.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except (ValueError, OSError):
        return {}


def history_keys(exclude_tag: str = "") -> dict[str, str]:
    """扫历史批次，返回 {job_key: '来源批次/作业号'}。

    🔴 2026-11-28（用户 P1 建议）：判重统一走 `tools/jobkey.py` 的 `key_of_case`，
    不再自己拼指纹 —— 那个模块是作业键的唯一权威（表达式分词 + 完整 settings 归一化），
    另写一套只会和它悄悄分叉。

    只读本地文件，不联网、不耗额度，所以预检里可以无条件跑。

    坑：`30_runs/wave_<tag>/jobs.jsonl` 里的 `case.settings` **不完整**（常只有
    simulationMode），必须把 `20_batches/<tag>.json` 的 settings 当底再叠 case，
    否则 decay/中性化 缺失会让不同模拟撞成同一个键。
    """
    seen: dict[str, str] = {}
    runs = ROOT / "30_runs"
    if not runs.exists():
        return seen
    for d in sorted(runs.glob("wave_*")):
        if not d.is_dir() or d.name == f"wave_{exclude_tag}":
            continue
        jp = d / "jobs.jsonl"
        if not jp.exists():
            continue
        tag = d.name[len("wave_"):]
        spec = _batch_spec(tag)
        for line in jp.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                job = json.loads(line)
            except ValueError:
                continue
            case = job.get("case") or {}
            if not case.get("expr"):
                continue
            k = key_of_case(spec, case)
            if k:
                seen.setdefault(k, f"{tag}/{job.get('job') or '?'}")
    return seen


def preflight(spec: dict, check_dedupe: bool = True) -> tuple[list[str], dict]:
    """返回 (错误列表, 信息字典)。有错误就不许提交。"""
    errs: list[str] = []
    warns: list[str] = []
    con = _fields_db()
    region = spec["region"]

    # 0. 🔴 研究卡闸门：没有卡不许跑
    # 2026-11-27：研究卡检查默认关闭 —— 总纲 U20（11-25 用户定）已取消研究卡，
    # 「结论写在 wb_queue 备注和 COLLAB 里」。这里留着开关是为了需要时能打开复核。
    # 不加判断直接保留旧硬闸，会让所有按 U20 写的批次跑不动（本次 300 条 U29 批次就是被它拦下的）。
    import os as _os
    if _os.environ.get("BRAIN_REQUIRE_RESEARCH_CARD") == "1":
        errs += _research_card_errors(spec)

    # 1. 字段存在性（本地库）
    missing = []
    for f in spec["fields"]:
        row = con.execute("SELECT type, cov, users, ds FROM fields WHERE region=? AND field=?",
                          (region, f)).fetchone()
        if not row:
            missing.append(f)
    if missing:
        errs.append(f"字段在 {region} 不存在：{missing}")

    # 2. 单数据集（**逐条**判，批次内可以跨数据集，但每条 alpha 只能一个）
    #    🔴 2026-11-16 起：默认强制 atom，不再只告警。
    #    分组字段（densify/bucket 内的 pv13_*、sta1_* 等）不算信号腿。
    strict = spec.get("strict_single_dataset", True)
    all_ds = set()
    for case in spec["cases"]:
        cf = case.get("fields") or spec["fields"]
        gfields = _group_fields(case["expr"])
        cf = [f for f in cf if f not in gfields]
        dss = {r[0] for r in con.execute(
            f"SELECT DISTINCT ds FROM fields WHERE region=? AND field IN ({','.join('?'*len(cf))})",
            (region, *cf))}
        all_ds |= dss
        # 混数据集：默认**拦截**（跨数据集加减 = 不是 atom，SC/PC 双高风险）
        if len(dss) > 1:
            msg = f"[{case['tag']}] 混数据集：{sorted(dss)} —— 违反 atom 铁律"
            if strict:
                errs.append(msg)
            else:
                warns.append(msg)
        want = case.get("dataset")
        if want and dss and want not in dss:
            errs.append(f"[{case['tag']}] 声明 dataset={want} 但字段属于 {sorted(dss)}")

    # 3. 逐条表达式
    seen = {}
    info_cases = []
    for case in spec["cases"]:
        tag, expr = case["tag"], case["expr"]
        p = parse_expr(expr)
        if p["unknown_calls"]:
            errs.append(f"[{tag}] 未知算子：{p['unknown_calls']}")
        if expr.count("(") != expr.count(")"):
            errs.append(f"[{tag}] 括号不配对")
        # 🔴 括号里不能有赋值语句：0.6*(s = ...; ...) 会被平台报
        #    `Unexpected character '='`，而且**一条语法错误会让同批其余全部 CANCELLED**。
        #    正确写法：先把每条腿算成变量，最后再组合（见 blaZldk6）。
        if re.search(r"\(\s*[A-Za-z_]\w*\s*=(?!=)", expr):
            errs.append(f"[{tag}] 括号内含赋值语句（应改成平铺 `a = ...; b = ...; 0.6*a+0.4*b`）")
        extra = set(p["fields"]) - set(spec["fields"])
        auxiliary = case.get("auxiliary_group")
        if auxiliary in extra and auxiliary in _group_fields(expr):
            found = con.execute("SELECT 1 FROM fields WHERE region=? AND field=? AND type='GROUP'",
                                (region, auxiliary)).fetchone()
            if found:
                extra.remove(auxiliary)
        if extra:
            errs.append(f"[{tag}] 表达式里有未声明字段：{sorted(extra)}")
        # alpha 身份 = 表达式 + 完整 settings（同一表达式不同 decay 是不同 alpha）。
        # 用 jobkey.key_of_case 而不是自己拼字符串：同批判重和历史判重必须是同一把尺子。
        key = key_of_case(spec, case)
        if key is None:      # 表达式分词失败 ⇒ 退回空白归一，宁严不松
            merged = dict(spec["settings"]); merged.update(case.get("settings") or {})
            key = re.sub(r"\s+", "", expr) + "|" + json.dumps(
                merged, sort_keys=True, ensure_ascii=False)
        if key in seen:
            errs.append(f"[{tag}] 与 {seen[key]} 的表达式+settings 完全相同（同批重复）")
        seen[key] = tag
        info_cases.append({"tag": tag, "n_ops": len(p["operators"]),
                           "n_fields": len(p["fields"]), "ops": p["operators"]})

    # 3.5 与本地历史批次去重（离线，不联网、不耗额度）
    # 🔴 2026-11-28（用户 P1 建议）：实测 wave 批次重复投了 1781 条（占可判定 9.39%），
    # 集中在 newds1×sweet_usa 680、ac2×ac_quick 300、ac3×ac_quick 300 三对，
    # 三对全是 allow_same_expr=True。根因是下面第 4 步只联网比对「已提交」的前 100 条
    # （order=-dateSubmitted），而这些未提交的批次 alpha 根本不在那一页里。
    # 现在提前用本地 job key 拦：同 settings + 同表达式一律算重复，除非显式 allow_repeat。
    hist = history_keys(exclude_tag=spec.get("tag") or "")
    dup_hist = []
    if hist:
        for case in spec["cases"]:
            k = key_of_case(spec, case)
            src = hist.get(k) if k else None
            if src:
                dup_hist.append((case["tag"], src))
        if dup_hist:
            head = "；".join(f"{t} ← {s}" for t, s in dup_hist[:3])
            msg = (f"{len(dup_hist)} 条与历史批次完全相同（同 settings + 同表达式），"
                   f"如 {head}")
            if spec.get("allow_repeat"):
                warns.append(msg + " —— 已按 allow_repeat 放行")
            else:
                errs.append(msg + "；确实要重跑请在该批次 json 里加 \"allow_repeat\": true")

    # 4. 与平台已有 alpha 去重（只看最近 200 条，够用）
    n_existing = 0
    if check_dedupe:
        try:
            from brain_client import BrainClient
            c = BrainClient(); c.login()
            r = c.get(f"https://api.worldquantbrain.com/users/self/alphas",
                      params={"limit": 100, "offset": 0, "order": "-dateSubmitted"})
            codes = set()
            if r.status_code == 200:
                for a in r.json().get("results", []):
                    code = (a.get("regular") or {}).get("code") or ""
                    if code:
                        codes.add(re.sub(r"\s+", "", code))
            n_existing = len(codes)
            for case in spec["cases"]:
                if re.sub(r"\s+", "", case["expr"]) in codes:
                    msg = f"[{case['tag']}] 平台上已有完全相同的表达式（可能只是 settings 不同）"
                    if spec.get("allow_same_expr"):
                        print(f"  ⚠️ {msg} —— 已按 allow_same_expr 放行，视为换 settings 的变体")
                    else:
                        errs.append(msg)
        except Exception as e:  # 网络问题不阻塞预检，但要标出来
            errs.append(f"⚠️ 联网去重失败（{type(e).__name__}: {e}）—— 加 --no-check 跳过或先修网络")

    return errs, {"cases": info_cases, "warns": warns, "datasets": sorted(all_ds),
                  "existing_checked": n_existing, "history_checked": len(hist),
                  "history_dups": len(dup_hist)}


def collect(c, alpha_id: str) -> dict:
    d = c.get_alpha_details(alpha_id)
    is_ = d.get("is") or {}
    st = is_.get("stats") or {}
    checks = is_.get("checks") or []
    code = (d.get("regular") or {}).get("code") or ""
    p = parse_expr(code) if code else {"operators": [], "fields": []}
    return {
        "alpha_id": alpha_id,
        "expr": code,
        "sharpe": is_.get("sharpe") or st.get("sharpe"),
        "fitness": is_.get("fitness") or st.get("fitness"),
        "tvr": is_.get("turnover") or st.get("turnover"),
        "margin_bp": round((is_.get("margin") or st.get("margin") or 0) * 10000, 2),
        "returns": is_.get("returns") or st.get("returns"),
        "n_ops": len(p["operators"]),
        "n_fields": len(p["fields"]),
        "checks": checks,
        "fails": [x.get("name") for x in checks if x.get("result") == "FAIL"],
        "warns": [f"{x.get('name')}={x.get('value')}" for x in checks
                  if x.get("result") == "WARNING"],
        "status": d.get("status"),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--submit", action="store_true", help="预检通过后真的提交模拟")
    ap.add_argument("--no-check", action="store_true", help="跳过联网去重")
    ap.add_argument("--wait", type=int, default=900, help="每条最长等待秒数")
    a = ap.parse_args(argv)

    spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    tag = spec["tag"]
    outdir = ROOT / "30_runs" / tag
    outdir.mkdir(parents=True, exist_ok=True)

    print(f"=== 预检 {tag} ===")
    errs, info = preflight(spec, check_dedupe=not a.no_check)
    print(f"数据集：{info['datasets']} ｜ 用例 {len(spec['cases'])} 条 ｜ "
          f"本地历史指纹 {info.get('history_checked', 0)} 条（命中 {info.get('history_dups', 0)}）｜ "
          f"平台已有表达式比对 {info['existing_checked']} 条")
    for c in info["cases"]:
        print(f"  {c['tag']:<6} 算子 {c['n_ops']:>2}  字段 {c['n_fields']}  {','.join(c['ops'])}")
    for w in info.get("warns", []):
        print(f"  ⚠️ {w}")
    if errs:
        print("\n❌ 预检未通过：")
        for e in errs:
            print("   -", e)
        return 1
    print("✅ 预检通过")
    if not a.submit:
        print("\n（--submit 才会真的发模拟）")
        return 0

    from brain_client import BrainClient
    c = BrainClient(); c.login()
    print(f"\n登录 OK user={c.user_id}")

    sim_data = []
    for case in spec["cases"]:
        st = dict(spec["settings"])
        st.setdefault("instrumentType", "EQUITY")
        st["region"] = spec["region"]
        st["universe"] = spec["universe"]
        st["delay"] = spec["delay"]
        # case 级覆盖放最后：允许单条改 universe / decay / 中性化
        st.update(case.get("settings") or {})
        sim_data.append({"type": "REGULAR", "settings": st, "regular": case["expr"]})

    print(f"提交 {len(sim_data)} 条模拟 ...")
    results = c.multi_simulate(sim_data)
    # 🔴 2026-11-28 修（Codex 审查 #3）：原来按 `enumerate(results)` 的下标去配 tag，
    # 而 multi_simulate 是按平台返回的 `children` 顺序拼结果的 —— 那个顺序**不保证**等于提交顺序
    # （总纲 P2 已记录批量回执会乱序）。一旦乱序，results.json / 台账里的 tag 就整体错位，
    # 后面 WorkBuddy 拿错配的结果调参。
    # 现在改成「拿 alpha 自己的表达式去认领 tag」：先按 expr 精确匹配，剩下的再按原下标兜底。
    want = {}
    for i, case in enumerate(spec["cases"]):
        want.setdefault(_norm_expr(case["expr"]), []).append(i)
    ids = []
    for i, r in enumerate(results):
        ids.append({"slot": i, "tag": None, "alpha_id": r.get("alpha_id"),
                    "status": r.get("status"), "error": r.get("error")})
    for item in ids:
        aid = item["alpha_id"]
        if not aid:
            continue
        try:
            code = ((c.get_alpha_details(aid).get("regular") or {}).get("code") or "")
        except Exception:  # noqa: BLE001
            code = ""
        bucket = want.get(_norm_expr(code))
        if bucket:
            item["slot"] = bucket.pop(0)
            item["tag"] = spec["cases"][item["slot"]]["tag"]
    used = {it["slot"] for it in ids if it["tag"]}
    rest = [i for i in range(len(spec["cases"])) if i not in used]
    for item in ids:
        if item["tag"] is None and rest:
            item["slot"] = rest.pop(0)
            item["tag"] = spec["cases"][item["slot"]]["tag"]
            item["tag_by"] = "index_fallback"
    for item in ids:
        item.setdefault("tag", f"slot{item['slot']}")
    if any(it.get("tag_by") == "index_fallback" for it in ids):
        print("  ⚠ 有回执没能按表达式认领，已按下标兜底 —— 请核对 ids.json 的 tag 是否对得上")
    (outdir / "ids.json").write_text(json.dumps(ids, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"返回 {len(results)} 条，alpha_id 已落盘（30_runs/{tag}/ids.json）")
    time.sleep(5)

    rows = []
    for item in ids:
        aid = item["alpha_id"]
        if not aid:
            print(f"  {item['tag']}: 无 alpha_id（{item.get('error')}）")
            continue
        t0 = time.time()
        rec = None
        while time.time() - t0 < a.wait:
            try:
                rec = collect(c, aid)
            except Exception as e:
                print(f"  {item['tag']}: 读取失败 {e}")
                time.sleep(10)
                continue
            if rec["sharpe"] is not None:
                break
            time.sleep(15)
        if not rec or rec["sharpe"] is None:
            print(f"  {item['tag']} {aid}: 超时未出指标")
            continue
        rec["tag"] = item["tag"]
        rows.append(rec)
        (outdir / "results.json").write_text(
            json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n=== 结果（{len(rows)}/{len(ids)} 收齐）===")
    hdr = f"{'tag':<6}{'alpha':<10}{'sh':>6}{'fit':>6}{'tvr':>7}{'mg':>7}{'ops':>4}{'fld':>4}  fails"
    print(hdr)
    for r in sorted(rows, key=lambda x: -(x["sharpe"] or -9)):
        print(f"{r['tag']:<6}{r['alpha_id']:<10}{r['sharpe'] or 0:>6.2f}{r['fitness'] or 0:>6.2f}"
              f"{(r['tvr'] or 0):>7.4f}{r['margin_bp']:>7.1f}{r['n_ops']:>4}{r['n_fields']:>4}  "
              f"{','.join(r['fails']) or '—'}")

    # ── 通道判定 ──────────────────────────────────────────────────
    print("\n=== 通道判定（REGULAR 完整；PP 缺 PPC/主题，只能待核）===")
    for r in rows:
        m = {"sharpe": r["sharpe"], "tvr": r["tvr"], "n_ops": r["n_ops"],
             "n_fields": r["n_fields"], "ppc": None, "theme_matched": None}
        reg = channels.assess_channel(r["checks"], "REGULAR", spec["region"], m)
        pp = channels.assess_channel(r["checks"], "PP", spec["region"], m)
        # target 允许两种写法：字符串（人看的说明）或 {"tvr_range": [lo, hi]}（机器判）。
        # 2026-11-28 修：原来直接 .get()，target 写成字符串就 AttributeError 崩在收尾，
        # 前面已经投出去的 alpha 白跑一趟（结果其实已落盘，但台账没写完）。
        _tgt = spec.get("target")
        _tr = _tgt.get("tvr_range") if isinstance(_tgt, dict) else None
        tvr_ok = "—" if not _tr else ("✅" if _tr[0] <= (r["tvr"] or 0) <= _tr[1] else "❌")
        print(f"  {r['tag']:<6}{r['alpha_id']:<10}换手{tvr_ok}  REGULAR={reg['verdict']:<8}"
              f"({','.join(reg['reason_codes']) or '-'})  PP={pp['verdict']}")

    # ── 台账 ──────────────────────────────────────────────────────
    best = max(rows, key=lambda x: x["sharpe"] or -9) if rows else None
    verdict, codes = "DEAD", ["NO_SIGNAL"]
    if not rows:
        # 🔴 一条都没收回来 ≠ 没信号。典型原因：批里一条语法错 ⇒ 整批 CANCELLED。
        verdict, codes = "AMBIGUOUS", ["NO_RESULT"]
        print("⚠️ 0 条结果：按 AMBIGUOUS 记，先去查是否整批被 CANCELLED，不要重跑")
    if best:
        reg = channels.assess_channel(best["checks"], "REGULAR", spec["region"], {})
        # 🔴 必须看 verdict，不能看 fails 是否为空 —— checks 未就绪时 fails 也是空
        if reg["verdict"] == "PASS":
            verdict, codes = "PASS", []
        elif reg["verdict"] == "PENDING":
            verdict, codes = "NEAR", ["PENDING"]
        elif best["sharpe"] and best["sharpe"] >= 1.0:
            verdict, codes = "NEAR", reg["reason_codes"] or ["OTHER"]
        else:
            verdict, codes = "DEAD", reg["reason_codes"] or ["OTHER"]
    row = {"tag": tag, "date": date.today().isoformat(),
           "research_id": spec.get("research_id"), "region": spec["region"],
           "delay": spec["delay"], "universe": spec["universe"],
           "dataset": (info["datasets"] or ["?"])[0], "alphas": len(rows),
           "best": {k: best[k] for k in ("alpha_id", "sharpe", "fitness", "tvr")} if best else None,
           "verdict": verdict, "reason_codes": codes, "channel": "PP",
           "next": "见 40_analysis/%s.md" % tag,
           "evidence": f"30_runs/{tag}/results.json"}
    with (ROOT / "30_runs" / "ledger.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"\n台账已追加：{verdict} {codes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
