# -*- coding: utf-8 -*-
"""作业判重键 v1 —— 唯一「可复用」判定。

协议原文（WORKFLOW.md §3 判重协议 v1）
    1. 按 FASTEXPR 词法切分表达式，**忽略 token 之间的空白**，
       保留 token 原文与顺序，包括标识符大小写、字面量、引号内空白、括号及参数。
    2. 无法可靠切分的旧表达式保留「待核」，不得参与复用。
    3. 省略参数、重排命名参数、等价算子、代数变形 —— 一律视为**不同键**。
    4. 判重键 = sha256(UTF-8(JSON([expr_tokens, effective_settings, alpha_type])))
       JSON 用对象键递归排序、紧凑分隔符、(ensure_ascii=False) 原始 Unicode、
       allow_nan=False（拒绝 NaN/Infinity）。
    5. 设置 = 批次配置 merge case 覆盖后的**已解析提交设置**；数组保持原序。
       平台默认值无证据时保留缺项；历史回执配置不完整时不得自动复用。

设计要点
    - 只归一化「空白」，不做任何语义等价（不折叠大小写、不去多余括号、不合并算子）。
    - 宁可多跑一次，也不要把不同作业当成同一个跳过。
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

__all__ = ["tokenize", "normalize_settings", "job_key", "dim_key", "mechanism_family",
           "effective_settings", "key_of_case", "UnparseableExpression"]

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
# 多字符运算符优先匹配，其余单字符
_MULTI_OPS = ("&&", "||", ">=", "<=", "==", "!=", "**")
_SINGLE_OPS = set("+-*/%^<>=!&|~?:;,.()[]{}")
_QUOTES = "'\""


class UnparseableExpression(ValueError):
    """表达式无法可靠词法切分 —— 按协议标「待核」，禁止复用。"""


def tokenize(expr: str) -> list[str]:
    """FASTEXPR 词法切分：忽略 token 间空白，保留 token 原文与顺序。

    - 标识符：保留大小写
    - 数字：保留字面量原文（含指数写法）
    - 字符串：保留引号与**引号内空白**
    - 括号/逗号/运算符：保留（括号结构影响键）
    无法可靠切分时抛 UnparseableExpression。
    """
    if expr is None:
        raise UnparseableExpression("expr 为 None")
    toks: list[str] = []
    i, n = 0, len(expr)
    while i < n:
        ch = expr[i]
        if ch.isspace():
            i += 1
            continue
        if ch in _QUOTES:
            q = ch
            j = i + 1
            buf = [q]
            closed = False
            while j < n:
                c = expr[j]
                if c == "\\" and j + 1 < n:
                    buf.append(expr[j:j + 2])
                    j += 2
                    continue
                buf.append(c)
                j += 1
                if c == q:
                    closed = True
                    break
            if not closed:
                raise UnparseableExpression(f"未闭合的引号：{expr[:40]}")
            toks.append("".join(buf))
            i = j
            continue
        m = _IDENT.match(expr, i)
        if m:
            toks.append(m.group(0))
            i = m.end()
            continue
        m = _NUMBER.match(expr, i)
        if m:
            toks.append(m.group(0))
            i = m.end()
            continue
        two = expr[i:i + 2]
        if two in _MULTI_OPS:
            toks.append(two)
            i += 2
            continue
        if ch in _SINGLE_OPS:
            toks.append(ch)
            i += 1
            continue
        raise UnparseableExpression(f"不可识别字符 {ch!r}：{expr[:40]}")
    if not toks:
        raise UnparseableExpression("空表达式")
    # 括号必须配平，否则视为无法可靠切分
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: list[str] = []
    for t in toks:
        if t in ("(", "[", "{"):
            stack.append(t)
        elif t in pairs:
            if not stack or stack[-1] != pairs[t]:
                raise UnparseableExpression(f"括号不配平：{expr[:40]}")
            stack.pop()
    if stack:
        raise UnparseableExpression(f"括号未闭合：{expr[:40]}")
    return toks


def _deep_sorted(obj: Any) -> Any:
    """递归排序对象键；数组保持原序。"""
    if isinstance(obj, dict):
        return {k: _deep_sorted(obj[k]) for k in sorted(obj)}
    if isinstance(obj, list):
        return [_deep_sorted(x) for x in obj]
    return obj


def _strict_dump(obj: Any) -> str:
    """紧凑、原始 Unicode、拒绝 NaN/Infinity —— 协议要求。"""
    return json.dumps(_deep_sorted(obj), ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False, sort_keys=False)


def normalize_settings(settings: dict) -> dict:
    """已解析提交设置：去 None 值（缺项保留为缺项），数组保持原序。"""
    out = {}
    for k, v in (settings or {}).items():
        if v is None:
            continue
        out[k] = v
    return out


def effective_settings(spec_settings: dict | None, case_settings: dict | None) -> dict:
    """批次配置 merge case 覆盖 == 实际提交设置。"""
    merged = dict(spec_settings or {})
    merged.update(case_settings or {})
    return normalize_settings(merged)


def job_key(expr: str, settings: dict, alpha_type: str = "REGULAR") -> str:
    """v1 判重键。表达式不可解析时抛 UnparseableExpression。"""
    toks = tokenize(expr)
    payload = [toks, normalize_settings(settings), alpha_type or "REGULAR"]
    try:
        blob = _strict_dump(payload)
    except ValueError as e:  # NaN / Infinity
        raise UnparseableExpression(f"设置含非法数值：{e}") from e
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def key_of_case(spec: dict, case: dict) -> str | None:
    """从批次 spec + case 算键；不可解析返回 None（待核）。"""
    try:
        st = effective_settings(spec.get("settings"), case.get("settings"))
        at = case.get("alpha_type") or spec.get("alpha_type") or "REGULAR"
        return job_key(case.get("expr") or "", st, at)
    except UnparseableExpression:
        return None


_MECH_FAMILIES = (
    ("ts_rank", "ts_rank"), ("ts_zscore", "ts_zscore"), ("ts_delta", "ts_delta"),
    ("ts_sum", "ts_sum"), ("ts_delay", "ts_delay"), ("ts_std_dev", "ts_std_dev"),
    ("ts_mean", "ts_mean"), ("ts_arg_min", "ts_arg_min"), ("ts_arg_max", "ts_arg_max"),
    ("ts_scale", "ts_scale"), ("ts_quantile", "ts_quantile"),
    ("level", "level"), ("reverse", "reverse"), ("inverse", "inverse"),
    ("rank", "rank"), ("zscore", "zscore"), ("quantile", "quantile"),
    ("normalize", "normalize"),
)


def mechanism_family(note: str, case: dict | None = None) -> str:
    """从 note / case 提取机制族（去掉窗口数字与下划线差异）。"""
    if case and case.get("mechanism"):
        return str(case["mechanism"])
    text = (note or "").lower().replace("_", "")
    for key, name in _MECH_FAMILIES:
        if key.replace("_", "") in text:
            return name
    return "unspecified"


def dim_key(region, universe, delay, dataset, field) -> str:
    """维度索引键：region|universe|delay|dataset|field（仅用于检索历史证据）。"""
    return "|".join("" if x is None else str(x)
                    for x in (region, universe, delay, dataset, field))
