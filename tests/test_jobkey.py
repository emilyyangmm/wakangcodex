# -*- coding: utf-8 -*-
"""作业键 v1 验收测试。

覆盖验收要求：
  1. 仅格式空白不同 → 同一键（可复用）
  2. 同字段换地区或配置 → 不同键（不可复用）
  3. 重排命名参数 / 省略参数 → 不同键（协议明确）
  4. 引号内空白 → 属于 token 原文，不同即不同键
  5. 无法切分 → None（待核，禁止复用）
  6. NaN/Infinity → 拒绝
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from jobkey import (UnparseableExpression, dim_key, effective_settings,  # noqa: E402
                    job_key, key_of_case, tokenize)

EXPR = "group_rank(ts_delta(winsorize(ts_backfill(close,120),std=4),5),subindustry)"
SPEC = {"settings": {"region": "USA", "universe": "TOP3000", "delay": 1, "decay": 4}}


def test_whitespace_only_difference_is_reusable():
    """仅格式空白不同 → 同一个键。"""
    a = job_key(EXPR, {"region": "USA"}, "REGULAR")
    b = job_key("group_rank( ts_delta( winsorize(ts_backfill(close,120),std=4),5 ) ,subindustry )",
                {"region": "USA"}, "REGULAR")
    assert a == b


def test_region_change_is_not_reusable():
    """同字段换地区 → 不同键（配置不同）。"""
    k_usa = key_of_case({"settings": SPEC["settings"]},
                        {"expr": EXPR, "fields": ["close"]})
    k_eur = key_of_case({"settings": {**SPEC["settings"], "region": "EUR"}},
                        {"expr": EXPR, "fields": ["close"]})
    assert k_usa != k_eur


def test_settings_override_changes_key():
    """同字段换 decay（case 覆盖）→ 不同键。"""
    base = key_of_case({"settings": SPEC["settings"]}, {"expr": EXPR})
    over = key_of_case({"settings": SPEC["settings"]},
                       {"expr": EXPR, "settings": {"decay": 16}})
    assert base != over


def test_named_param_reorder_is_not_reusable():
    """重排命名参数 → 不同键（协议：保留参数顺序）。"""
    k1 = job_key("ts_regression(close, volume, 20, lag=0, rettype=2)", {}, "REGULAR")
    k2 = job_key("ts_regression(close, volume, 20, rettype=2, lag=0)", {}, "REGULAR")
    assert k1 != k2


def test_case_sensitivity_preserved():
    """标识符大小写不同 → 不同键（保留 token 原文）。"""
    assert job_key("rank(close)", {}, "REGULAR") != job_key("rank(Close)", {}, "REGULAR")


def test_quoted_whitespace_preserved():
    """引号内空白属于 token 原文 → 不同即不同键。"""
    k1 = job_key("bucket(rank(x), range='0,1,0.1')", {}, "REGULAR")
    k2 = job_key("bucket(rank(x), range='0, 1, 0.1')", {}, "REGULAR")
    assert k1 != k2


def test_unparseable_returns_none():
    """未闭合引号 → 待核（None），禁止复用。"""
    assert key_of_case({}, {"expr": "rank('abc)"}) is None
    with pytest.raises(UnparseableExpression):
        job_key("rank(", {}, "REGULAR")


def test_nan_rejected():
    """设置含 NaN → 拒绝（协议 allow_nan=False）。"""
    with pytest.raises(UnparseableExpression):
        job_key("rank(close)", {"truncation": float("nan")}, "REGULAR")


def test_tokenize_ignores_intertoken_space_only():
    assert tokenize("a +  b") == ["a", "+", "b"]
    assert tokenize("' a b '") == ["' a b '"]


def test_dim_key_format():
    assert dim_key("USA", "TOP3000", 1, "analyst4", "f1") == "USA|TOP3000|1|analyst4|f1"
