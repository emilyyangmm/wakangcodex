# -*- coding: utf-8 -*-
"""⚠️ 已停用（2026-11-28）。请改用 `tools/wbq_backfill.py`。

停用原因（用户校准后确认判据错）：
    1. 这里 `margin < 6bp 且换手>25%` 就判死 —— 用 138 条已提交 alpha 校准过：
       margin 中位 15.5bp / p10 6.1bp / 17 条 < 12bp，**薄 margin 不是判死理由**。
    2. 这里把 LOW_SHARPE / LOW_FITNESS 的 FAIL 当死因，但平台对 HKG/IND 这类小池
       只给 WARNING 就收（实证 ZYmpXAKn 1.14/0.46 已 ACTIVE）。
    3. 读的是 `_wbq_checks.json` 旧快照，不是现读；且完全没有读 `color`（U25 红标）。

新脚本 `wbq_backfill.py` 的口径：WARNING 一律不拦、margin 只进排序、
卡点只有平台 FAIL + 换手>70% + PC/SC>0.70 + 尾部死 + 空持仓/dd=0 + U25 红标。

原逻辑保留在下面只为可追溯，加 `--force` 才会真的跑。
"""
import json
import os
import sys

if "--force" not in sys.argv:
    print(__doc__)
    print("（要跑旧逻辑请加 --force，但结论不可信）")
    raise SystemExit(1)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

CHK = json.load(open("30_runs/_wbq_checks.json", encoding="utf-8"))
Q = {}
import wb_queue  # noqa: E402
Q = wb_queue.state()

# 队列备注里已经出现过 PC 的（历史 FULL 读数）
PC_NOTE = {}
for aid, it in Q.items():
    note = it.get("note") or ""
    if "PC " in note:
        try:
            PC_NOTE[aid] = float(note.rsplit("PC ", 1)[1].split()[0])
        except (ValueError, IndexError):
            pass


def verdict(aid, rec):
    """返回 (状态, 一句话结论)。"""
    fails = [f["name"] for f in rec.get("fails") or []]
    sh, fit = rec.get("sh") or 0, rec.get("fit") or 0
    tvr, mg = rec.get("tvr") or 0, rec.get("margin") or 0
    dd = rec.get("dd") or 0
    pc = rec.get("pc") or PC_NOTE.get(aid)

    if pc and pc > 0.75:
        return "dropped", "PC %.3f 超 0.70 线（同质化），再调也没用" % pc
    if "LOW_2Y_SHARPE" in fails and (rec.get("dd") or 0) > 0:
        return "dropped", "近两年没信号（LOW_2Y FAIL），只剩历史段撑 Sharpe"
    if "CONCENTRATED_WEIGHT" in fails and mg < 100:
        return "dropped", "持仓集中度 FAIL 且 margin 只有 %.0fbp，压集中度会同时压掉信号" % mg
    if "LOW_FITNESS" in fails and fit < 0.9:
        return "dropped", "Fitness %.2f 硬 FAIL，换手 %.0f%% 撑不起来" % (fit, tvr * 100)
    if mg < 6 and tvr > 0.25:
        return "dropped", "margin %.1fbp / 换手 %.0f%%：毛收益被成本吃光，Sharpe 再高也没有经济含义" % (mg, tvr * 100)
    if "LOW_SHARPE" in fails and mg < 20:
        return "dropped", "Sharpe %.2f FAIL 且 margin 只有 %.0fbp，两条都不够" % (sh, mg)
    if "IS_LADDER_SHARPE" in fails:
        return "dropped", "IS_LADDER FAIL（分层不单调），这个调法救不回来"
    if not fails:
        if mg >= 12 and tvr <= 0.20:
            return "done", "零 FAIL：Sharpe %.2f / Fit %.2f / 换手 %.1f%% / margin %.0fbp，可直接报（等 SC/PC）" % (
                sh, fit, tvr * 100, mg)
        return "todo", "零 FAIL 但 margin 只有 %.1fbp / 换手 %.0f%%，性价比低，排在厚 margin 之后" % (mg, tvr * 100)
    if fails == ["LOW_SUB_UNIVERSE_SHARPE"] and mg >= 12:
        return "doing", "只挂 LOW_SUBU（%.2f/%.2f），厚 margin %.0fbp：换 MARKET 中性化，R4/Q1 已验证能修" % (
            next(f["value"] for f in rec["fails"] if f["name"] == "LOW_SUB_UNIVERSE_SHARPE"),
            next(f["limit"] for f in rec["fails"] if f["name"] == "LOW_SUB_UNIVERSE_SHARPE"), mg)
    if fails == ["LOW_SHARPE"] and mg >= 25:
        return "doing", "只差 Sharpe %.2f→1.58（差 %.2f），margin %.0fbp 够厚：微调 decay/窗口即可" % (
            sh, 1.58 - sh, mg)
    if "LOW_SUB_UNIVERSE_SHARPE" in fails:
        return "todo", "挂 LOW_SUBU 但 margin 只有 %.0fbp，修好后也薄" % mg
    return "todo", "其他 FAIL：%s" % ",".join(fails)


rows = []
for aid, rec in CHK.items():
    if not rec.get("ok"):
        continue
    st, why = verdict(aid, rec)
    rows.append({"alpha": aid, "st": st, "why": why, "sh": rec.get("sh"), "fit": rec.get("fit"),
                 "tvr": rec.get("tvr"), "mg": rec.get("margin"), "dd": rec.get("dd"),
                 "pc": rec.get("pc") or PC_NOTE.get(aid),
                 "fails": ",".join(f["name"] for f in rec.get("fails") or []) or "-",
                 "ds": (Q.get(aid) or {}).get("dataset") or "", "fld": (Q.get(aid) or {}).get("field") or ""})

order = {"done": 0, "doing": 1, "todo": 2, "dropped": 3}
rows.sort(key=lambda r: (order[r["st"]], -(r["mg"] or 0)))

json.dump(rows, open("30_runs/_wbq_verdict.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

from collections import Counter
print(Counter(r["st"] for r in rows))
print()
for r in rows:
    print("%-8s %-9s %-8s sh=%.2f fit=%.2f tvr=%5.1f%% mg=%6.1fbp dd=%5.1f%% pc=%s fail=%-28s %s" % (
        r["alpha"], r["st"], (r["ds"] or "")[:9], r["sh"] or 0, r["fit"] or 0, (r["tvr"] or 0) * 100,
        r["mg"] or 0, (r["dd"] or 0) * 100, r["pc"], r["fails"], (r["fld"] or "")[:34]))
    print("          →", r["why"])
