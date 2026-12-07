# -*- coding: utf-8 -*-
"""把比赛协议的长文本切成句子，按关键字打印（便于读规则）。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
f = ROOT / "40_analysis" / "_AQP_rules.txt"
text = f.read_text(encoding="utf-8")

# 按句号切，保留足够上下文
sents = re.split(r"(?<=[.!?])\s+", text)
keys = sys.argv[1:] or ["tag", "three", "Out-Sample", "stipend", "point", "November", "description"]

seen = set()
for s in sents:
    low = s.lower()
    if any(k.lower() in low for k in keys):
        s = s.strip()
        if s[:80] in seen:
            continue
        seen.add(s[:80])
        print(s[:600])
        print("-" * 100)
