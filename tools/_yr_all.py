# -*- coding: utf-8 -*-
"""只读：打印 alpha 的**全部**逐年 Sharpe（read_candidates 只留最后 4 年，看不出是否单调衰减）。"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib")); sys.path.insert(0, str(ROOT / "tools"))
from brain_client import BrainClient
import read_candidates as rc

c = BrainClient()
c.login()
for aid in sys.argv[1:]:
    y = rc.get_ready(c, f"{rc.API}/alphas/{aid}/recordsets/yearly-stats") or {}
    yi, si = rc.column(y, "year"), rc.column(y, "sharpe")
    rows = [(r[yi], r[si]) for r in y.get("records") or []] if yi is not None else []
    print(aid, " ".join(f"{yr}:{('%.2f' % s) if s is not None else '-'}" for yr, s in rows))
