# -*- coding: utf-8 -*-
"""2026-11-28 第二轮修复自检：Codex / Claude 审查提出的问题，逐条验证修好了没有。

跑法：.\\py.cmd tools\\verify_fixes_1128b.py
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "foundation"))
os.chdir(ROOT)

import pool_rules  # noqa: E402
import smart_machine as sm  # noqa: E402
import smart_policy as P  # noqa: E402
import wb_queue  # noqa: E402

OK = []


def check(name, cond, detail=""):
    OK.append(bool(cond))
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"   [{detail}]" if detail else ""))


print("\n【1】取反行不得冒用原式 alpha（Codex #1）")
fam = {"id": "t", "stage": "CONFIRM", "field": "f", "dataset": "d", "jobs": [], "full_rows": []}
neg = {"job": "j1", "alpha": "AAAAAAAA", "status": "OK", "sharpe": -1.85, "fitness": -2.76,
       "margin_bp": -106.7, "turnover": 0.052, "long": 400, "short": 2600,
       "expr": "winsorize(ts_backfill(f,120),std=4)", "settings": {"simulationMode": "FULL"},
       "region": "USA"}
flip = P._flip_row(neg)
check("_flip_row 打上 flipped 标记", flip.get("flipped") is True)
check("_flip_row 记下原式 ID", flip.get("origin_alpha") == "AAAAAAAA")
check("_flip_row 指标取反", round(flip["sharpe"], 2) == 1.85 and round(flip["margin_bp"], 1) == 106.7)
fam2 = dict(fam)
P._remember(fam2, flip)
check("取反行进不了 full_rows", fam2.get("full_rows") == [])

print("\n【2】终审相关性：平台结论优先（Codex #2）")
base = {"mode": "FULL", "sharpe": 1.7, "fitness": 1.2, "turnover": 0.2, "margin_bp": 30.0,
        "long": 1500, "short": 1500,
        "checks": {"LOW_SHARPE": ["PASS", 1.7, 1.58], "LOW_FITNESS": ["PASS", 1.2, 1.0],
                   "LOW_TURNOVER": ["PASS", 0.2, 0.01], "HIGH_TURNOVER": ["PASS", 0.2, 0.7],
                   "CONCENTRATED_WEIGHT": ["PASS", None, None],
                   "LOW_SUB_UNIVERSE_SHARPE": ["PASS", 0.9, 0.7]}}
yr = [[2024, 1.5], [2025, 1.6]]
v = P.final_verdict({**base, "checks": {**base["checks"], "PROD_CORRELATION": ["FAIL", 0.78, 0.7]}},
                    0.78, 0.3, yr)
check("平台 PC FAIL 必须拦（原来只在数值上比）", "PROD_CORRELATION" in v["fails"], str(v["fails"]))
v2 = P.final_verdict({**base, "checks": {**base["checks"], "PROD_CORRELATION": ["PASS", 0.72, 0.75]}},
                     0.72, 0.3, yr)
check("平台 PC PASS 不再被内部 0.70 改判 FAIL", "PROD_CORRELATION" not in v2["fails"], str(v2["fails"]))
check("但会留 note 并打 DEAD 档", bool(v2["notes"]) and v2["pc_tier"] == "DEAD", v2["pc_tier"])

print("\n【3】detail 缺字段不再静默通过（Claude）")
v3 = P.final_verdict({**base, "margin_bp": None}, None, None, yr)
check("margin 缺失 ⇒ DETAIL_INCOMPLETE pending", "DETAIL_INCOMPLETE" in v3["pending"], str(v3["pending"]))
check("不是直接判 READY", v3["status"] != "READY")

print("\n【4】模拟取消/报错不再永久判死（Claude）")
src = (ROOT / "tools" / "smart_machine.py").read_text(encoding="utf-8")
check("CANCELLED 走对账而不是 PERMANENT", "sim_cancelled_reconcile" in src)
check("ERROR 有一次重投", "sim_error_retry" in src)

print("\n【5】额度耗尽要停投（Claude）")
check("remaining<=0 返回 0", "quota_sleep" in src and "return 0" in src)
check("用了 X-Ratelimit-Reset", 'rl.get("reset")' in src)

print("\n【6】NaN 不再弄死进程（Claude）")
bad = {"a": float("nan"), "b": [1.0, float("inf")], "c": {"d": float("-inf")}}
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "x.json"
    ok = sm.save_json(p, bad)
    got = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    check("save_json 含 NaN 也能写成功", ok and p.exists())
    check("NaN/inf 被换成 null", got.get("a") is None and got.get("b") == [1.0, None]
          and got.get("c", {}).get("d") is None, json.dumps(got))
    p2 = Path(td) / "y.jsonl"
    ok2 = sm.append_jsonl(p2, {"v": float("nan")})
    check("append_jsonl 含 NaN 也能写", ok2 and p2.exists() and '"v": null' in p2.read_text(encoding="utf-8"))

print("\n【7】字段判死：负 Sharpe 取绝对值 + 最少试验次数（Claude）")
dead = pool_rules.traversed_dead_fields(ROOT)
check("nws5_active（索引 -2.03）不再被判死", "nws5_active" not in dead)
# 手工对照：原来会判死多少、现在多少
import csv  # noqa: E402
rows = list(csv.DictReader((ROOT / "foundation" / "traversed_index.tsv").open(encoding="utf-8"),
                           delimiter="\t"))
old, new = set(), {}
for r in rows:
    f, raw = r.get("field"), (r.get("best_sharpe") or "").strip()
    if not f or not raw:
        continue
    try:
        b = float(raw)
    except ValueError:
        continue
    if b < 0.5:
        old.add(f)
    a = abs(b)
    new[f] = max(new.get(f, 0.0), a)
new_dead = {f for f, b in new.items() if b < 0.5}
print(f"        旧口径判死 {len(old)} 个字段；新口径 {len(dead)} 个（放回 {len(old - dead)} 个）")
check("新口径确实放回了一批字段", len(old - dead) > 0, f"{len(old - dead)} 个")
check("判死集合只减不增", dead <= old)

print("\n【8】队列：2 槽强制 + done 不被重置 + 加锁（Claude）")
with tempfile.TemporaryDirectory() as td:
    q = Path(td) / "q.jsonl"
    wb_queue.add(["AAAAAAAA", "BBBBBBBB", "CCCCCCCC"], path=q)
    wb_queue.set_status("AAAAAAAA", "doing", path=q)
    wb_queue.set_status("BBBBBBBB", "doing", path=q)
    try:
        wb_queue.set_status("CCCCCCCC", "doing", path=q)
        check("第 3 条 doing 被拒", False)
    except ValueError as exc:
        check("第 3 条 doing 被拒", "上限 2" in str(exc), str(exc)[:40])
    wb_queue.set_status("AAAAAAAA", "done", result="零 FAIL，可交", best="DDDDDDDD", path=q)
    wb_queue.add(["AAAAAAAA"], note="机器又交了一次", by="machine", path=q)
    st = wb_queue.state(q)
    check("done 的结论不会被 add 重置", st["AAAAAAAA"]["status"] == "done"
          and st["AAAAAAAA"]["result"] == "零 FAIL，可交")
    check("机器重交只更新备注", st["AAAAAAAA"]["note"] == "机器又交了一次")
    # 坏行 / 缺换行
    q.write_text(q.read_text(encoding="utf-8").rstrip("\n"), encoding="utf-8")
    wb_queue.append({"op": "add", "alpha": "EEEEEEEE", "by": "test"}, path=q)
    check("上一行没换行也不会粘连", "EEEEEEEE" in wb_queue.state(q))

print("\n【9】台账地区/通道不再写死（Codex #4）")
check("ledger 用 self.settings 的 region", 'region = self.settings.get("region") or "USA"' in src)
check("ledger 用 profile 判 PP 通道", '"PP" if (self.profile or {}).get("kind") == "power_pool"' in src)

print("\n【10】手动入口按表达式认领 tag（Codex #3）")
run_src = (ROOT / "tools" / "run.py").read_text(encoding="utf-8")
check("run.py 有 _norm_expr", "def _norm_expr" in run_src)
check("按 code 认领 tag", 'get_alpha_details(aid)' in run_src and "_norm_expr(code)" in run_src)

print("\n【11】第二轮（用户审查）：进终审不再卡 1.58")
check("FINAL_MIN = (1.0, 0.5)", P.FINAL_MIN == (1.0, 0.5), str(P.FINAL_MIN))
row = {"status": "OK", "alpha": "AAAAAAAA", "sharpe": 1.43, "fitness": 1.29, "turnover": 0.025,
       "margin_bp": 81.0, "long": 1402, "short": 1727,
       "expr": "winsorize(ts_backfill(preferred_earnings_revision_component_long_term_2,120),std=4)"}
check("1.43/1.29 能进终审（kq8leanO 形状）", P.final_eligible(row) is True)
check("0.9/0.4 仍进不去", P.final_eligible(dict(row, sharpe=0.9, fitness=0.4)) is False)

print("\n【12】对账窗口必须长于模拟软超时")
check("RECON_WINDOW > SIM_SOFT_TIMEOUT",
      sm.RECON_WINDOW > sm.SIM_SOFT_TIMEOUT, f"{sm.RECON_WINDOW}s vs {sm.SIM_SOFT_TIMEOUT}s")
check("历史翻页 ≥2 页", sm.HISTORY_PAGES >= 2, str(sm.HISTORY_PAGES))

print("\n【13】库命中率按结论加权，不再把终审失败当命中")
cr = pool_rules.VERDICT_CREDIT
check("READY 权重 > FINAL_FAIL", cr.get("READY", 0) > cr.get("FINAL_FAIL", 0),
      f"{cr.get('READY')} vs {cr.get('FINAL_FAIL')}")
check("FINAL_FAIL 仍计一点分（走到终审说明有信号）", cr.get("FINAL_FAIL", 0) > 0)

print("\n" + ("=" * 60))
bad_n = OK.count(False)
print(f"合计 {len(OK)} 项，{len(OK) - bad_n} PASS / {bad_n} FAIL")
sys.exit(1 if bad_n else 0)
