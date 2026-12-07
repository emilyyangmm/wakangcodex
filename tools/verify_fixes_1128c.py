# -*- coding: utf-8 -*-
"""P1~P3 三项修复的自检（2026-11-28 第三轮）。

跑法：./py.cmd tools/verify_fixes_1128c.py
全部 PASS 退出码 0，有 FAIL 退出码 1。

覆盖：
    P1  重复投递检查（tools/check_duplicate_submissions.py）能跑出结论
    P2  429 空转：退避常量、_fill 不计进展、ceiling=0 不被 falsy 吞
    P3  HKG/IND 低 Sharpe FIT 能进终审（按地区分档）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lib"))
os.chdir(ROOT)

import tools.smart_machine as sm          # noqa: E402
import tools.smart_policy as P            # noqa: E402

PASS, FAIL = 0, 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS  {name}" + (f"   [{detail}]" if detail else ""))
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f"   [{detail}]" if detail else ""))


def sec(title):
    print(f"\n【{title}】")


# ---------------------------------------------------------------- P1
sec("P1 重复投递检查（脚本能跑、能出结论）")
script = os.path.join(ROOT, "tools", "check_duplicate_submissions.py")
check("脚本存在", os.path.exists(script))
report_path = os.path.join(ROOT, "30_runs", "_dup_report.json")
proc = subprocess.run([sys.executable, script, "--json", "30_runs/_dup_report.json"],
                      cwd=ROOT, capture_output=True, text=True, timeout=600)
check("脚本能跑完（有重复时退出码 1）", proc.returncode in (0, 1),
      f"exit={proc.returncode}")
check("报告已写出", os.path.exists(report_path))
if os.path.exists(report_path):
    rep = json.load(open(report_path, encoding="utf-8"))
    check("报告字段齐全", {"strict_buckets", "dup_groups", "wasted_sims",
                          "repost_actions", "details"} <= set(rep))
    check("smart 机器人内部重复为 0（89 次重投都真丢了）",
          not any(d["sources"] == ["smart"] for d in rep.get("details") or []),
          f"smart 重复 {sum(d['wasted'] for d in (rep.get('details') or []) if d['sources'] == ['smart'])} 条")
    pairs = {}
    for d in rep.get("details") or []:
        names = sorted(d.get("batches") or [])
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                pairs[tuple((names[i], names[j]))] = pairs.get(tuple((names[i], names[j])), 0) + d["wasted"]
    check("能算出批次对（跨批次重复的病灶）", bool(pairs),
          f"{len(pairs)} 对，最大 {max(pairs.values()) if pairs else 0} 条")
    check("报告里带重投动作统计", set(rep.get("repost_actions") or {}) >=
          {"requeue", "hard_timeout_requeue", "post_uncertain"})

# ---------------------------------------------------------------- P2
sec("P2 429 空转：退避 + 不计进展")
check("THROTTLE_BACKOFF_BASE 存在且合理",
      hasattr(sm, "THROTTLE_BACKOFF_BASE") and 5 <= sm.THROTTLE_BACKOFF_BASE <= 60,
      f"{getattr(sm, 'THROTTLE_BACKOFF_BASE', None)}s")
check("THROTTLE_BACKOFF_MAX 存在且封顶",
      hasattr(sm, "THROTTLE_BACKOFF_MAX") and sm.THROTTLE_BACKOFF_MAX <= 600,
      f"{getattr(sm, 'THROTTLE_BACKOFF_MAX', None)}s")


class _FakeThrottle:
    slots = 6
    ai = {"slot_cap": 6}
    dirty = False

    def __init__(self):
        self.t = 1000.0
        self.state = {"ceiling": {}, "ratelimit": {"remaining": 5000, "at": 1000.0, "reset": 0.0}}
        self.events = []

    def clock(self):
        return self.t

    def _event(self, kind, **kw):
        self.events.append((kind, kw))

    def _slots_used(self):
        return 0


fake = _FakeThrottle()
b1 = sm.SmartMachine._throttle(fake, fake.t)
# 带 ±25% 抖动（防两个 worker 同步重试），判区间不判等号
check("第一次退避在 BASE±25%",
      sm.THROTTLE_BACKOFF_BASE * 0.75 <= b1 <= sm.THROTTLE_BACKOFF_BASE * 1.25, f"{b1}s")
check("退避窗口内 _capacity 返回 0",
      sm.SmartMachine._capacity(fake) == 0)
seq = [b1]
for _ in range(7):
    fake.t += 1
    seq.append(sm.SmartMachine._throttle(fake, fake.t))
check("退避逐次翻倍（含抖动，看包络）",
      seq[1] > seq[0] * 1.2 and seq[2] > seq[1] * 1.2, str(seq[:3]))
check("退避封顶", max(seq) <= sm.THROTTLE_BACKOFF_MAX, f"max={max(seq)}")
check("ceiling 允许 0（slots_used=0 时不再硬留 1 槽）",
      fake.state["ceiling"]["value"] == 0)
check("ceiling=0 不被 falsy 判断吞掉（_capacity 仍为 0）",
      sm.SmartMachine._capacity(fake) == 0)
fake.t = fake.state["throttle_until"] + 1
check("退避到点恢复满并发", sm.SmartMachine._capacity(fake) == 6)
sm.SmartMachine._throttle_clear(fake)
check("投成功后清退避标记",
      "throttle_streak" not in fake.state and "throttle_until" not in fake.state)

src = open(os.path.join(ROOT, "tools", "smart_machine.py"), encoding="utf-8").read()
fill_src = src.split("def _fill(self):")[1].split("def _compat_key")[0]
check("_fill 里 throttled 分支在 posted=True 之前", "if outcome == \"throttled\":" in fill_src
      and fill_src.index("if outcome == \"throttled\":") < fill_src.index("posted = True"))
check("429 不再写 max(1, slots_used) 当 ceiling",
      "max(1, self._slots_used())" not in src)

# ---------------------------------------------------------------- P3
sec("P3 小池地区低 Sharpe/FIT 也能进终审")
check("FINAL_MIN_SMALL 存在", hasattr(P, "FINAL_MIN_SMALL"), str(getattr(P, "FINAL_MIN_SMALL", None)))
check("FINAL_MIN_SMALL 比 FINAL_MIN 松",
      P.FINAL_MIN_SMALL[0] < P.FINAL_MIN[0] and P.FINAL_MIN_SMALL[1] < P.FINAL_MIN[1])
check("final_min 按地区分档", P.final_min("USA") == P.FINAL_MIN
      and P.final_min("HKG") == P.FINAL_MIN_SMALL)
check("拿不到地区时按最严处理", P.final_min(None) == P.FINAL_MIN)

# 真实样本：HKG ZYmpXAKn 已提交 ACTIVE，sh=1.14 / fit=0.46，三项全 WARNING
hkg = {"sharpe": 1.14, "fitness": 0.46, "turnover": 0.05, "status": "OK",
       "expr": "rank(ts_delta(ts_backfill(rsk62_return,120),5))", "alpha": "ZYmpXAKn"}
check("HKG 1.14/0.46 在 USA 进不了终审（对照）", P.final_eligible(hkg, "USA") is False)
check("HKG 1.14/0.46 在 HKG 能进终审", P.final_eligible(hkg, "HKG") is True)
check("IND 同形状也能进", P.final_eligible(hkg, "IND") is True)
# 平台侧确认过：6 项 REQUIRED_CHECKS 一项不缺，WARNING 不进 fails
fake_detail = {"mode": "FULL", "sharpe": 1.14, "fitness": 0.46, "turnover": 0.05,
               "margin_bp": 3.29, "long": 0.6, "short": 0.4,
               "checks": {"LOW_SHARPE": ("WARNING", 1.14, 1.58),
                          "LOW_FITNESS": ("WARNING", 0.46, 1.0),
                          "LOW_TURNOVER": ("PASS", 0.05, 0.01),
                          "HIGH_TURNOVER": ("PASS", 0.05, 0.7),
                          "CONCENTRATED_WEIGHT": ("WARNING", 0.49, 0.1),
                          "LOW_SUB_UNIVERSE_SHARPE": ("PASS", 1.27, 0.68),
                          "SELF_CORRELATION": ("PASS", 0.31, 0.7),
                          "PROD_CORRELATION": ("PASS", 0.22, 0.7)}}
v = P.final_verdict(fake_detail, 0.22, 0.31, None)
check("WARNING 不进 fails（平台收的货不该被本地判死）", not v["fails"], str(v["fails"]))
# YEARLY 是本地尾段保护（平台不看），缺了只能打标，不能堵死可交档
check("YEARLY 只打标不否决（能进可交档的未决项集合）",
      not v["fails"] and set(v["pending"]) <= P.LATE_CHECKS,
      f"pending={v['pending']}")
check("LATE_CHECKS 含 YEARLY 与相关性两项",
      {"YEARLY", "PROD_CORRELATION", "SELF_CORRELATION"} <= P.LATE_CHECKS)

check("SUBMITTABLE 不进自动 WB 队列（可交的货不该丢给人工）",
      "SUBMITTABLE" not in sm.AUTO_WB_VERDICTS, str(sm.AUTO_WB_VERDICTS))
check("面板把 SUBMITTABLE 与 READY 一起放「可交」栏",
      '("READY", "SUBMITTABLE")' in src)

# ---------------------------------------------------------------- 收尾
print("\n" + "=" * 60)
print(f"合计 {PASS + FAIL} 项，{PASS} PASS / {FAIL} FAIL")
print("=" * 60)
sys.exit(1 if FAIL else 0)
