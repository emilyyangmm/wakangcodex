# -*- coding: utf-8 -*-
"""2026-11-28 三项修复的落地自检：反向取反 / 厚 margin 通道 / PC 长轮询 / 新字段优先。

用法：python tools/verify_1128.py
重启回测器之后跑一次，全 PASS 才说明新代码生效。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "foundation"))
sys.path.insert(0, str(ROOT / "tools"))

import smart_policy as P  # noqa: E402
import smart_machine as sm  # noqa: E402

RUN = ROOT / "30_runs" / "smart_usa_d1_sweet"
ok = True


def check(name, cond, detail=""):
    global ok
    ok = ok and bool(cond)
    print(f"{'✅' if cond else '❌'} {name}{('  ' + detail) if detail else ''}")


# 1) 反向取反
row = {"job": "j1", "expr": "winsorize(ts_backfill(f,120),std=4)", "status": "OK", "alpha": "A",
       "sharpe": -1.85, "fitness": -2.76, "margin_bp": -106.7, "turnover": 0.052,
       "long": 400, "short": 2600, "yearly": [[2023, -1.2]]}
flip = P._flip_row(row)
check("反向取反 _flip_row", flip["expr"].startswith("reverse(") and flip["sharpe"] == 1.85
      and flip["margin_bp"] == 106.7 and (flip["long"], flip["short"]) == (2600, 400))

fam = {"id": "f1", "field": "f", "dataset": "ds", "stage": "FIRST", "status": "ACTIVE"}
neg = dict(row, job="j1")
pos = dict(row, job="j2", sharpe=0.57, fitness=0.19, margin_bp=2.1, long=1500, short=1500)
d = P.decide(fam, [neg, pos], {"first_is_full": True})
check("first_is_full 不再丢负向强信号", d.get("verdict") is None and fam.get("flipped") == 1,
      f"next={d.get('next')}")

# 2) 厚 margin 通道
th = {"job": "j3", "expr": "rank(f)", "status": "OK", "alpha": "B", "sharpe": 1.05,
      "fitness": 0.95, "margin_bp": 75.0, "turnover": 0.04, "long": 900, "short": 900}
check("thick() 认厚 margin 慢信号", P.thick(th))
thin = dict(th, margin_bp=3.0)
check("thick() 不认薄 margin", not P.thick(thin))
fam2 = {"id": "f2", "field": "f", "dataset": "ds", "stage": "FIRST", "status": "ACTIVE"}
d2 = P.decide(fam2, [th], {"first_is_full": True})
check("厚 margin 不判 NO_SEED", d2.get("verdict") is None, f"next={d2.get('next')}")

# 3) PC 长轮询
check("LONG_CHECK 含 pc/sc/submit_check", set(sm.LONG_CHECK) == {"pc", "sc", "submit_check"})

# 4) 新字段优先级
state = json.loads((RUN / "state.json").read_text(encoding="utf-8"))
pri = state["ai"].get("priority") or []
check("priority 已灌入冷门/广度字段", len(pri) > 500, f"priority={len(pri)}")

print("\n" + ("全部 PASS" if ok else "有 FAIL —— 重启回测器后再跑一次"))
sys.exit(0 if ok else 1)
