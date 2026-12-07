# -*- coding: utf-8 -*-
"""知识闸门：跑批前校验研究卡的「依据」与「覆盖计划」。

验收口径（WORKFLOW.md §94 / Codex 约定）
    1. 校验发生在**建占位卡和写队列之前**。
    2. 「依据」必须写明：来源、适用范围、本批采取的动作。
    3. 「覆盖计划」必须包含：字段分母、计划机制。
    4. 空标题、占位文字（跑完补 / TODO / 待补 / 占位）一律不通过。

用法
    from knowledge_gate import validate_card
    res = validate_card(Path("10_research/R20261120_001.md"))
    if not res.ok: sys.exit(res.report())

命令行自检
    python tools/knowledge_gate.py 10_research/Rxxx.md
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

__all__ = ["validate_card", "GateResult", "card_path"]

# 占位/未完成标记
PLACEHOLDER = ("跑完补", "待补", "todo", "tbd", "占位", "待填", "xxx", "???", "略")

# 「依据」三类要素
SOURCE_HINTS = ("§", ".md", ".py", ".jsonl", "R2026", "post", "帖", "批次", "ledger",
                "lessons", "论坛", "docs", "http")
SCOPE_HINTS = ("USA", "EUR", "ASI", "GLB", "IND", "CHN", "KOR", "HKG", "AMR",
               "地区", "股票池", "池", "TOP", "delay", "字段族", "机制", "数据类别",
               "VECTOR", "MATRIX")
ACTION_HINTS = ("选用", "避开", "排除", "保留", "采用", "改为", "加对照", "对照",
                "复验", "复核", "分地区", "限制", "扩测", "取反", "用作", "因此",
                "于是", "所以", "决定", "跳过", "铺满", "铺开", "抽样", "轮转",
                "扩窗", "加窗", "切到", "换成", "改用")

# 「覆盖计划」两类要素
MECH_HINTS = ("水平", "变化", "相对位置", "稳定性", "机制", "level", "delta",
              "ts_rank", "ts_zscore", "ts_std_dev")
DENOM_PATTERNS = (
    re.compile(r"字段分母\s*[:：]?\s*(\d+)"),
    re.compile(r"计划(?:覆盖)?字段\s*[:：]?\s*(\d+)"),
    re.compile(r"字段总数\s*[:：]?\s*(\d+)"),
    re.compile(r"(\d+)\s*个?字段"),
)


@dataclass
class GateResult:
    ok: bool
    problems: list[str] = field(default_factory=list)
    facts: dict = field(default_factory=dict)

    def report(self) -> str:
        if self.ok:
            return (f"知识闸门通过：字段分母={self.facts.get('fields_denominator')} "
                    f"机制={','.join(self.facts.get('mechanisms') or []) or '未列'}")
        lines = ["知识闸门未通过："] + [f"  - {p}" for p in self.problems]
        return "\n".join(lines)


def card_path(root: Path, research_id: str) -> Path:
    return root / "10_research" / f"{research_id}.md"


def _split_sections(text: str) -> dict[str, str]:
    """按 ## / ### 标题切段，返回 {标题: 正文}。"""
    out: dict[str, str] = {}
    cur = ""
    buf: list[str] = []
    for line in text.splitlines():
        m = re.match(r"^#{1,4}\s*(.+?)\s*$", line)
        if m:
            if cur:
                out[cur] = "\n".join(buf).strip()
            cur = m.group(1).strip()
            buf = []
        else:
            buf.append(line)
    if cur:
        out[cur] = "\n".join(buf).strip()
    return out


def _is_placeholder(line: str) -> bool:
    s = line.strip().strip("-*|").strip()
    if not s:
        return True
    low = s.lower()
    return any(p in low for p in PLACEHOLDER)


def _content_lines(body: str) -> list[str]:
    return [ln for ln in body.splitlines() if ln.strip()]


def _find_section(sections: dict[str, str], *keys: str) -> str | None:
    for title, body in sections.items():
        if any(k in title for k in keys):
            return body
    return None


def validate_card(path: Path) -> GateResult:
    problems: list[str] = []
    facts: dict = {}
    if not path.exists():
        return GateResult(False, [f"研究卡不存在：{path}"], facts)
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return GateResult(False, ["研究卡为空"], facts)

    sections = _split_sections(text)

    # ---------------- 依据 ----------------
    basis = _find_section(sections, "依据", "知识依据")
    if basis is None:
        problems.append("缺「依据」小节（需列出查到的经验及其影响）")
    else:
        lines = _content_lines(basis)
        real = [ln for ln in lines if not _is_placeholder(ln)]
        if not real:
            problems.append("「依据」只有空标题或占位文字")
        else:
            joined = " ".join(real)
            has_src = any(h in joined for h in SOURCE_HINTS)
            has_scope = any(h in joined for h in SCOPE_HINTS)
            has_action = any(h in joined for h in ACTION_HINTS)
            if not has_src:
                problems.append("「依据」未写来源（文件名/§/批次/帖子编号）")
            if not has_scope:
                problems.append("「依据」未写适用范围（地区/池/delay/字段族/机制）")
            if not has_action:
                problems.append("「依据」未写本批采取的动作（选用/避开/加对照/复验…）")
            facts["basis_entries"] = len(real)

    # ---------------- 覆盖计划 ----------------
    plan = _find_section(sections, "覆盖计划", "覆盖")
    if plan is None:
        problems.append("缺「覆盖计划」小节（需含字段分母与计划机制）")
    else:
        lines = _content_lines(plan)
        real = [ln for ln in lines if not _is_placeholder(ln)]
        if not real:
            problems.append("「覆盖计划」只有空标题或占位文字")
        joined = "\n".join(real)
        denom = None
        for pat in DENOM_PATTERNS:
            m = pat.search(joined)
            if m:
                denom = int(m.group(1))
                break
        if denom is None:
            problems.append("「覆盖计划」缺字段分母（如「字段分母：60」）")
        facts["fields_denominator"] = denom
        mechs = [h for h in MECH_HINTS if h in joined]
        if not mechs:
            problems.append("「覆盖计划」未列计划机制（水平/变化/相对位置/稳定性）")
        facts["mechanisms"] = mechs

    return GateResult(not problems, problems, facts)


def main() -> int:
    if len(sys.argv) < 2:
        print("用法：python tools/knowledge_gate.py <研究卡路径>")
        return 2
    res = validate_card(Path(sys.argv[1]))
    print(res.report())
    return 0 if res.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
