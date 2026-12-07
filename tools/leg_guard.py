# -*- coding: utf-8 -*-
"""leg_guard —— 批次预检：字段存在性 + 类型 + 同腿撞车 + 算子数/字段数。

存在的理由（两条都是本项目真金白银踩过的）：
  1. 「交完一条还用同腿组 ⇒ 其余候选 SC 当场重算作废」（0.56~0.70 → 0.72~0.91，实测）。
  2. 「vec_avg(MATRIX) 静默 FAIL」——不报错、无 alpha、白烧配额。

用法：
    python tools/leg_guard.py 20_batches/us31_a.json          # 查一个批次
    python tools/leg_guard.py --expr "group_rank(close,industry)"
    python tools/leg_guard.py 20_batches/us31_a.json --strict  # 有撞车/未知字段则退出码 1

判定口径（阈值全部来自 foundation/gates.py，不写字面量）：
  · 未知字段         → BLOCK（拼错或该区没上架）
  · GROUP 当数值用   → BLOCK（提示放 group_* 第二参数）
  · VECTOR 未解包    → BLOCK（提示最内层 vec_*）
  · MATRIX 套 vec_*  → BLOCK（静默 FAIL 陷阱）
  · 与已提交 alpha 的字段交集 Jaccard >= gates.LEG_JACCARD_BLOCK → BLOCK
  · >= gates.LEG_JACCARD_WARN                                    → WARN
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "foundation"))
import gates  # noqa: E402
import channels  # noqa: E402

DB = ROOT / "foundation" / "fields.sqlite"
OPS = json.load(open(ROOT / "foundation" / "operators.json", encoding="utf-8"))
OP_NAMES = {o["name"] for o in OPS}
VEC_OPS = {"vec_avg", "vec_sum", "vec_max", "vec_min", "vec_range",
           "vec_stddev", "vec_count"}
GROUP_TOKENS = {"subindustry", "industry", "sector", "market", "country",
                "exchange", "currency", "densify"}

# 阈值全部来自 foundation，本文件不写字面量
LEG_BLOCK = gates.LEG_JACCARD_BLOCK
LEG_WARN = gates.LEG_JACCARD_WARN
N_OPS_MAX = channels.PP_GATE["N_OPS_MAX"]
N_FIELDS_MAX = channels.PP_GATE["N_FIELDS_MAX"]

IDENT = re.compile(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\b")


def load_fields(region: str) -> dict[str, str]:
    db = sqlite3.connect(DB)
    rows = db.execute(
        "select field, type from fields where region=? group by field", (region,))
    return {f: t for f, t in rows}


def parse_expr(expr: str, fmap: dict[str, str], channel: str = "REGULAR"):
    """返回 (fields, ops, unknown, problems)。"""
    fields, ops, unknown, problems = [], [], [], []
    # 多语句里的局部变量：`x = ...;` 左侧不是字段
    locals_ = set(re.findall(r"(?:^|;)\s*([a-zA-Z_]\w*)\s*=", expr))
    # 具名参数（winsorize(x,std=4) / trade_when(...,filter=false) / bucket(...,range='...')）
    # 同样不是字段 —— 否则 std / filter / range 会被误报成未知标识符
    locals_ |= set(re.findall(r"([a-zA-Z_]\w*)\s*=(?!=)", expr))
    toks = IDENT.findall(expr)
    for t in toks:
        if t in OP_NAMES:
            ops.append(t)
            continue
        if t in GROUP_TOKENS or t in locals_:
            continue
        if t in fmap:
            fields.append(t)
            continue
        if re.fullmatch(r"[0-9.eE+-]+", t):
            continue
        unknown.append(t)

    fields = sorted(set(fields))
    for f in fields:
        ft = (fmap.get(f) or "").upper()
        wrapped = re.search(r"vec_\w+\s*\(\s*" + re.escape(f) + r"\s*\)", expr) is not None
        inner_ts = re.search(r"vec_\w+\s*\(\s*(ts_\w+|rank|group_rank)\s*\(", expr) is not None
        if ft == "GROUP":
            # 允许的正确用法：作为 group_* 的最后一个参数，形如 `, FIELD)`。
            # 只要该字段每一次出现都长这样，就不算「当数值用」。
            n_all = len(re.findall(re.escape(f), expr))
            n_arg = len(re.findall(r",\s*" + re.escape(f) + r"\s*\)", expr))
            if not (n_arg and n_all == n_arg):
                problems.append(f"[GROUP] {f} 只能当 group_* 的第二参数，不能当数值输入")
        elif ft == "VECTOR":
            if not wrapped:
                problems.append(f"[VECTOR] {f} 必须先 vec_* 解包（最内层），否则 event 报错")
            elif inner_ts:
                problems.append(f"[VECTOR] {f} 的解包不在最内层：vec_*(ts_*(...)) 会报 event 错")
        elif ft == "MATRIX" and wrapped:
            problems.append(f"[MATRIX] {f} 被套了 vec_* → 静默 FAIL，白烧配额")

    # 算子/字段数：只有 PP 通道有 8/3 上限，REGULAR 走 64/不限
    if channel in ("PP", "PPAC"):
        if len(ops) > N_OPS_MAX:
            problems.append(f"[SIZE·PP] 算子 {len(ops)} > {N_OPS_MAX}")
        if len(fields) > N_FIELDS_MAX:
            problems.append(f"[SIZE·PP] 字段 {len(fields)} > {N_FIELDS_MAX}")
    return fields, sorted(set(ops)), unknown, problems


def is_hard(p: str) -> bool:
    """硬阻断 vs 提示。PP 尺寸问题在 REGULAR 通道下不算硬伤。"""
    if p.endswith("（警告）") or p.startswith("[SIZE·PP]"):
        return False
    return True


def load_submitted() -> list[dict]:
    p = ROOT / "30_runs" / "submissions.jsonl"
    if not p.exists():
        return []
    out = []
    for ln in p.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            d = json.loads(ln)
        except Exception:
            continue
        if d.get("expr") or d.get("leg_signature"):
            out.append(d)
    return out


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def check_case(case: dict, region: str, fmap: dict, submitted: list[dict],
               channel: str = "REGULAR", verbose=True) -> list[str]:
    expr = case.get("expr") or ""
    tag = case.get("tag") or "?"
    fields, ops, unknown, problems = parse_expr(expr, fmap, channel)
    if unknown:
        problems.append("[UNKNOWN] 库里没有这些标识符：" + ", ".join(unknown))

    # 撞车检查
    # 🔴 只在同 region 内比：SC/PC 都是 region 作用域的，拿 USA 批次去和 IND 的
    #    已提交 alpha 比字段 Jaccard 会误报（同名字段跨区是两条独立 alpha）。
    #    region 为 None 的老记录无法判断 ⇒ 保守地照比，宁可多一条警告。
    fset = set(fields)
    for s in submitted:
        sreg = s.get("region")
        if sreg and region and str(sreg).upper() != str(region).upper():
            continue
        sf = set(s.get("leg_signature") or [])
        if not sf and s.get("expr"):
            sf = set(parse_expr(s["expr"], fmap)[0])
        if not sf:
            continue
        j = jaccard(fset, sf)
        if j >= LEG_BLOCK:
            problems.append(
                f"[LEG] 与已提交 {s.get('aid')}（{sreg or 'region未知'}）字段交集 {j:.2f} "
                f">= {LEG_BLOCK} ⇒ 交这条会把它挤掉（SC 重算）")
        elif j >= LEG_WARN:
            problems.append(
                f"[LEG] 与已提交 {s.get('aid')}（{sreg or 'region未知'}）交集 {j:.2f} "
                f">= {LEG_WARN}（警告）")

    if verbose:
        flag = "BLOCK" if any(is_hard(p) for p in problems) else "OK"
        print(f"  {flag:<5} {tag:<16} 字段{len(fields)} 算子{len(ops)}")
        if fields:
            print(f"        fields: {', '.join(fields)}")
        for p in problems:
            print(f"        {p}")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", nargs="?", help="20_batches/<tag>.json")
    ap.add_argument("--expr", help="直接检查一条表达式")
    ap.add_argument("--region", default=None)
    ap.add_argument("--channel", default=None, choices=["REGULAR", "PP", "PPAC"])
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()

    spec = None
    if a.spec:
        spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
        region = a.region or spec.get("region") or "USA"
        channel = a.channel or (spec.get("target") or {}).get("channel") or "REGULAR"
        cases = spec.get("cases") or []
    elif a.expr:
        region = a.region or "USA"
        channel = a.channel or "REGULAR"
        cases = [{"tag": "adhoc", "expr": a.expr}]
    else:
        ap.print_help()
        return 2

    fmap = load_fields(region)
    submitted = load_submitted()
    print(f"region={region}  channel={channel}  字段库 {len(fmap)} 条  "
          f"已提交带表达式的 {len(submitted)} 条")
    if not submitted:
        print("  ⚠️ submissions.jsonl 里没有带 expr/leg_signature 的记录 ⇒ 撞车检查为空，"
              "等于没查。补一条 leg_signature 才能生效。")

    bad = 0
    for c in cases:
        probs = check_case(c, region, fmap, submitted, channel)
        if any(is_hard(p) for p in probs):
            bad += 1

    print(f"\n合计 {len(cases)} 条，BLOCK {bad} 条")
    return 1 if (a.strict and bad) else 0


if __name__ == "__main__":
    sys.exit(main())
