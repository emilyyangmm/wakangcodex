# -*- coding: utf-8 -*-
"""知识闸门验收测试：占位卡/空标题必须拦下，真实卡必须放行。"""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
TMP = ROOT / "tests" / "_tmp_cards"


@pytest.fixture()
def tmp(tmp_path=None):
    """沙箱只允许写工作区，改用工作区内临时目录。"""
    shutil.rmtree(TMP, ignore_errors=True)
    TMP.mkdir(parents=True, exist_ok=True)
    yield TMP
    shutil.rmtree(TMP, ignore_errors=True)
from knowledge_gate import validate_card  # noqa: E402

PLACEHOLDER_CARD = """# R20261120_900

- 创建：2026-11-20 11:40（produce 自动建占位）
- 批次 tag：`smoke1`
- 主题：smoke
- 规模：2 条

## 假设（跑完补）

## 结果（跑完补）
"""

GOOD_CARD = """# R20261120_901

## 机制

分析师一致预期修正存在信息扩散，用时序变化捕捉未被消化的修正。

## 否定条件

若一阶 1.2/0.7 在该数据集全部字段均未入围，则本机制不成立。

## 依据

- `foundation/lessons.md §10`：同字段族 PC 有地区差异（USA 0.72~0.93，GLB 0.25）
  → 适用范围：USA/TOP3000/delay1；对本批动作：**保留 USA 与 GLB 两支分别复核 PC**
- `foundation/field_selection.md`：alphaCount 3~5 档命中率最低 0.8%
  → 适用范围：USA 甜点区字段；动作：**避开 3~5 档，选 11~20 与 0 档作对照**

## 覆盖计划

- 字段分母：60（该数据集甜点区可用字段总数），本轮计划 5 个
- 机制：每字段跑水平、变化、相对位置、稳定性四类代表式，共 12 条/字段
- 预算：快筛 60 条；入围字段再扩窗；FULL 复核预算 6 条
"""

EMPTY_HEADINGS = """# R20261120_902

## 依据

## 覆盖计划
"""


def test_placeholder_card_rejected(tmp):
    p = tmp / "R20261120_900.md"
    p.write_text(PLACEHOLDER_CARD, encoding="utf-8")
    res = validate_card(p)
    assert not res.ok
    joined = " ".join(res.problems)
    assert "依据" in joined or "占位" in joined


def test_empty_headings_rejected(tmp):
    p = tmp / "R20261120_902.md"
    p.write_text(EMPTY_HEADINGS, encoding="utf-8")
    res = validate_card(p)
    assert not res.ok
    assert any("空标题" in x or "占位" in x for x in res.problems)


def test_complete_card_passes(tmp):
    p = tmp / "R20261120_901.md"
    p.write_text(GOOD_CARD, encoding="utf-8")
    res = validate_card(p)
    assert res.ok, res.problems
    assert res.facts["fields_denominator"] == 60
    assert res.facts["mechanisms"]


def test_missing_card_rejected(tmp):
    res = validate_card(tmp / "nope.md")
    assert not res.ok
    assert "不存在" in res.problems[0]


def test_basis_without_action_rejected(tmp):
    """依据只写来源、不写动作 → 拦下。"""
    card = """## 依据

- 见 foundation/lessons.md

## 覆盖计划

- 字段分母：10
- 机制：水平、变化
"""
    p = tmp / "R1.md"
    p.write_text(card, encoding="utf-8")
    res = validate_card(p)
    assert not res.ok
    assert any("动作" in x for x in res.problems)
