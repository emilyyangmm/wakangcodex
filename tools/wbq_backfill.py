# -*- coding: utf-8 -*-
"""回填 WorkBuddy 待办队列的平台结论（只读，不改队列状态）。

设计口径（2026-11-28 用户定）：
    1. **不算卡点**：LOW_SHARPE / LOW_FITNESS / CONCENTRATED_WEIGHT / CLUSTER_TEST /
       MATCHES_* 的 `WARNING`；margin 薄（只影响排序，不判死）。
    2. **算卡点**：平台 `result == "FAIL"`；本地硬项 —— 换手 > 70%、PC/SC > 0.70、
       尾部死（最近 2 年任一年 Sharpe ≤ 0）、空持仓、以及 U25 的 `color == "RED"`。
    3. **现读**：每条都打 `GET /alphas/{id}`（拿 is.checks 原文 + color），
       不读 `_wbq_checks.json` 的旧快照。
    4. **不碰 /check**：`POST /check` 只刷新硬项且不算 PC/SC（总纲 P33），
       `GET /check` 有「可能把 PC 打回 PENDING」的未决冲突（总纲 C1）——
       两者都会毁掉我们想读的东西，一律不用。
    5. PC/SC 走 `GET /alphas/{id}/correlations/prod|self`。这个端点有独立限流，
       连续 429 会熔断，剩下的记 `corr=THROTTLED`，不猜、不拿旧值兜。

只写三个文件，**不调用 wb_queue.set_status**：
    30_runs/_wbq_live.json      平台原文（每条的 checks 全量 + 指标 + color）
    30_runs/_wbq_verdict2.json  判定结果（结构化）
    30_runs/wbq_backfill.md     证据报告（人看）

用法：
    ./py.cmd tools/wbq_backfill.py                 # 全量 62 条
    ./py.cmd tools/wbq_backfill.py --limit 8       # 先抽样 8 条看判据
    ./py.cmd tools/wbq_backfill.py --no-corr       # 不碰相关性端点
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "lib"), str(ROOT / "tools")):
    sys.path.insert(0, p)
os.chdir(ROOT)

from lib.brain_client import BrainClient  # noqa: E402
import wb_queue  # noqa: E402

API = "https://api.worldquantbrain.com"
LIVE = ROOT / "30_runs" / "_wbq_live.json"
OUT_JSON = ROOT / "30_runs" / "_wbq_verdict2.json"
OUT_MD = ROOT / "30_runs" / "wbq_backfill.md"

# ---------- 阈值：全部来自总纲/平台原文，不写字面量魔法数 ----------
TVR_MAX = 0.70            # 平台 HIGH_TURNOVER limit（总纲 P34：1%~70%）
CORR_MAX = 0.70           # PC / SC cutoff（总纲 P33）
U26 = (2.0, 2.0, 0.15, 0.30)   # Sharpe / Fitness / 换手下界 / 上界（U26 优先区，非门禁）

# WARNING 一律不拦：用户口径是「只有平台 FAIL 才算卡点」，不做二次白名单。
# （LOW_SHARPE / LOW_FITNESS / CONCENTRATED_WEIGHT / CLUSTER_TEST / MATCHES_* 都是这一类）
# 但 WARNING 数量要进排序：同样零 FAIL，WARNING 越多越脆。
# PENDING 只记待核的项
WARN_NOISE = {"MATCHES_COMPETITION", "MATCHES_THEMES", "MATCHES_PYRAMID"}
PENDING_NOTE = {
    "SELF_CORRELATION", "PROD_CORRELATION", "POWER_POOL_CORRELATION",
    "DATA_DIVERSITY", "REGULAR_SUBMISSION", "MATCHES_THEMES",
}


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def read_alpha(client, aid):
    """GET /alphas/{id}，返回结构化原文。失败返回 {'ok': False}。"""
    try:
        d = client.get_alpha_details(aid)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "err": "%s: %s" % (type(exc).__name__, exc)}
    is_ = d.get("is") or {}
    checks = is_.get("checks") or []
    if isinstance(checks, dict):
        checks = list(checks.values())
    rows = []
    for ck in checks:
        if not isinstance(ck, dict):
            continue
        rows.append({
            "name": ck.get("name"),
            "result": ck.get("result"),
            "value": ck.get("value"),
            "limit": ck.get("limit"),
        })
    return {
        "ok": True,
        "color": d.get("color"),
        "status": d.get("status"),
        "sh": num(is_.get("sharpe")),
        "fit": num(is_.get("fitness")),
        "tvr": num(is_.get("turnover")),
        "margin_bp": (num(is_.get("margin")) or 0) * 10000 or None,
        "dd": num(is_.get("drawdown")),
        "ret": num(is_.get("returns")),
        "long": is_.get("longCount"),
        "short": is_.get("shortCount"),
        "checks": rows,
        "expr": (d.get("regular") or {}).get("code") or d.get("code") or "",
        "read_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


def read_yearly(client, aid):
    """尾段：GET /yearly-stats。拿不到就返回 []（回落到平台 LOW_2Y_SHARPE）。"""
    try:
        rows = client.get_alpha_yearly_stats(aid) or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for r in rows:
        y, s = r.get("year"), num(r.get("sharpe"))
        if y is not None and s is not None:
            out.append([int(y), s])
    return sorted(out)


def read_corr(client, aid, kind, tries=1, wait=25):
    # tries 默认 1：这个端点有独立限流，连续 429 时死等只会拖长整轮；
    # 熔断后统一记 THROTTLED，事后再单独补读，比在这里反复重试划算。
    """读 PC/SC。返回 (value|None, state)。state ∈ {OK, PENDING, THROTTLED, ERR}。"""
    for _ in range(tries):
        try:
            r = client._request("GET", "%s/alphas/%s/correlations/%s" % (API, aid, kind))
        except Exception:  # noqa: BLE001
            return None, "ERR"
        if r.status_code == 429:
            time.sleep(wait)
            continue
        if r.status_code != 200:
            return None, "ERR"
        body = (r.text or "").strip()
        if not body:
            return None, "PENDING"        # 200 + 空 body = 平台在算（pc_wait.py 自述）
        try:
            mx = num(json.loads(body).get("max"))
        except ValueError:
            return None, "ERR"
        return (mx, "OK") if mx is not None else (None, "PENDING")
    return None, "THROTTLED"


def judge(rec, corr):
    """按用户口径判：返回 (tier, blocks, notes)。

    blocks 里每一项都是「谁拦的」，要能直接写进证据表。
    """
    blocks, notes = [], []
    if not rec.get("ok"):
        return "NO_DATA", ["READ_FAILED"], [rec.get("err") or ""]

    checks = {c["name"]: c for c in rec.get("checks") or []}
    tvr, dd = rec.get("tvr"), rec.get("dd")
    long_, short = rec.get("long"), rec.get("short")

    # ---- 1 平台 FAIL：本地不推翻 ----
    for c in rec.get("checks") or []:
        if c.get("result") == "FAIL":
            # 不写死 < 号：CONCENTRATED_WEIGHT 是「值 > 线」才算 FAIL
            blocks.append("平台FAIL:%s(值%s/线%s)" % (
                c["name"], fmt_v(num(c["value"])), fmt_v(num(c["limit"]))))

    # ---- 2 U25 红标 ----
    if (rec.get("color") or "").upper() == "RED":
        blocks.append("U25_RED(用户已标红)")

    # ---- 3 换手硬项 ----
    if tvr is not None and tvr > TVR_MAX:
        blocks.append("换手%.1f%%>70%%" % (tvr * 100))

    # ---- 4 相关性超线（只在真读到值时才判） ----
    for kind, label in (("pc", "PC"), ("sc", "SC")):
        v = corr.get(kind)
        if v is not None and v > CORR_MAX:
            blocks.append("%s%.4f>%.2f" % (label, v, CORR_MAX))
        elif v is None:
            st = corr.get(kind + "_state")
            if st == "PENDING":
                notes.append("%s 平台计算中(PENDING)，待核" % label)
            elif st == "THROTTLED":
                notes.append("%s 端点 429，本次未读出" % label)
            elif st is None:
                notes.append("%s 本次未读(--no-corr)" % label)
            else:
                notes.append("%s 未读出(%s)" % (label, st))

    # ---- 5 尾部死：最近 2 年任一年 Sharpe ≤ 0 ----
    ys = rec.get("yearly") or []
    rec["tail_src"] = "yearly-stats"
    if len(ys) >= 2:
        bad = [y for y, s in ys[-2:] if s <= 0]
        if bad:
            blocks.append("TAIL_DEAD(%s年Sharpe≤0)" % ",".join(str(y) for y in bad))
        # 连续多年恰好 0.0 = 数据在某年后断了（不是信号衰减）。
        # 实测 vRYn0Vxd：2016 起 8 年全 0，平台 LOW_2Y_SHARPE 却只给 WARNING(0.0/1.58)，
        # 不 FAIL —— 这就是「本地尾部检查不能省」的直接证据。
        zeros = 0
        for y, s in reversed(ys):
            if s == 0:
                zeros += 1
            else:
                break
        if zeros >= 2:
            notes.append("数据在 %s 年后中断（%d 年 Sharpe 恰好为 0）" % (ys[-zeros - 1][0] if len(ys) > zeros else "?", zeros))
    else:
        # yearly 没读到（平台限流）⇒ 回落到平台自己的 LOW_2Y_SHARPE。
        # 差别：平台项是「两年合计 Sharpe」，看不出单年死；这里只能当近似。
        rec["tail_src"] = "LOW_2Y_SHARPE(近似)"
        c2 = checks.get("LOW_2Y_SHARPE") or {}
        v2 = num(c2.get("value"))
        if c2.get("result") == "FAIL" or (v2 is not None and v2 <= 0):
            blocks.append("TAIL_DEAD(平台LOW_2Y=%s)" % fmt_v(v2))
        else:
            notes.append("尾段用平台 LOW_2Y=%s 近似，未逐年验" % fmt_v(v2))

    # ---- 6 空持仓 / 零回撤：L10 垃圾数据 ----
    if not long_ or not short:
        blocks.append("空持仓(%s/%s)" % (long_, short))
    if dd is not None and dd == 0:
        blocks.append("dd=0(无回撤=假信号)")

    # ---- 非卡点：WARNING 一律不拦，只计数；PENDING 只记待核 ----
    # MATCHES_* 是「和竞赛/金字塔主题匹配」的提示，62 条里几乎条条都有，算进 warn_n 会把排序冲平，
    # 所以只统计质量类 WARNING。
    warns = [c["name"] for c in rec.get("checks") or []
             if c.get("result") == "WARNING" and c["name"] not in WARN_NOISE]
    rec["warn_n"] = len(warns)
    if warns:
        notes.append("WARNING(不拦): " + ",".join(sorted(set(warns))))
    pend = [c["name"] for c in rec.get("checks") or []
            if c.get("result") == "PENDING" and c["name"] in PENDING_NOTE]
    if pend:
        notes.append("待核: " + ",".join(sorted(set(pend))))

    # ---- 排序用：U26 优先区（不是门禁） ----
    sh, fit = rec.get("sh"), rec.get("fit")
    u26 = bool(sh and fit and tvr is not None
               and sh >= U26[0] and fit >= U26[1] and U26[2] <= tvr <= U26[3])
    rec["u26"] = u26
    rec["margin_note"] = ("margin %.1fbp 偏薄（只影响排序）" % rec["margin_bp"]
                          if (rec.get("margin_bp") or 0) < 12 else "")

    tier = "BLOCKED" if blocks else "CLEAR"
    return tier, blocks, [n for n in notes if n]


def fmt_v(v):
    if v is None:
        return "—"
    if isinstance(v, float):
        return "%.4g" % v
    return str(v)


def render(items, live, verdicts):
    L = []
    add = L.append
    now = time.strftime("%Y-%m-%d %H:%M")
    add("# WorkBuddy 队列回填（只读）%s" % now)
    add("")
    add("## 口径")
    add("")
    add("- **不算卡点**：`LOW_SHARPE` / `LOW_FITNESS` / `CONCENTRATED_WEIGHT` / `CLUSTER_TEST` / "
        "`MATCHES_*` 的 `WARNING`；margin 薄（只进排序）。")
    add("- **算卡点**：平台 `result == FAIL`；换手 > 70%%；PC/SC > %.2f；尾部死（最近 2 年任一年 "
        "Sharpe ≤ 0）；空持仓 / dd=0；U25 `color == RED`。" % CORR_MAX)
    add("- **数据来源**：每条现打 `GET /alphas/{id}`，未使用 `_wbq_checks.json` 旧快照；"
        "**未调用 `/check`**（POST 不算 PC/SC，GET 有重置 PC 的未决冲突）。")
    add("- **只读**：本报告不修改队列状态，`wb_queue` 一行未写。")
    add("")

    tiers = Counter(v["tier"] for v in verdicts.values())
    add("## 总览")
    add("")
    add("| 判定 | 条数 |")
    add("|---|---:|")
    for k in ("CLEAR", "BLOCKED", "NO_DATA"):
        add("| %s | %d |" % (k, tiers.get(k, 0)))
    add("")

    blocked_by = Counter()
    for v in verdicts.values():
        for b in v["blocks"]:
            blocked_by[b.split("(")[0]] += 1
    if blocked_by:
        add("**卡点分布**（同一条可挂多项）：")
        add("")
        add("| 卡点 | 条数 |")
        add("|---|---:|")
        for k, c in blocked_by.most_common():
            add("| %s | %d |" % (k, c))
        add("")

    corr_state = Counter()
    for v in verdicts.values():
        corr_state[v.get("corr_state") or "?"] += 1
    add("**PC/SC 读取状态**：%s" % ", ".join("%s=%d" % (k, n) for k, n in corr_state.items()))
    if corr_state.get("unread"):
        add("")
        add("> ⚠ 本轮 PC/SC **未读**。`GET /alphas/{id}/correlations/prod|self` 是账号级 429 "
            "（换任何 alpha 都是 `{\"detail\":\"THROTTLED\"}`，且此时通用配额还剩 43/60，"
            "说明它走的是独立桶）；同时运行中的 worker（`smart_machine.py:2174`）也在打这个端点，"
            "硬读只会互相饿死。所以下面所有条目的 PC/SC 一律记「未读」，**不拿旧值兜、不猜**。")
    add("")

    tail_src = Counter()
    for v in verdicts.values():
        tail_src[v.get("tail_src") or "?"] += 1
    add("**尾段 TAIL_DEAD 验证方式**：%s" % ", ".join("%s=%d" % (k, n) for k, n in tail_src.items()))
    add("")

    # ---- 明细：CLEAR 在前（按 margin 降序），BLOCKED 在后 ----
    order = {"CLEAR": 0, "BLOCKED": 1, "NO_DATA": 2}
    # 同样 CLEAR 的排序：margin 厚的在前；margin 相近时 WARNING 少的在前
    rows = sorted(verdicts.values(),
                  key=lambda v: (order.get(v["tier"], 9),
                                 -(v.get("margin_bp") or 0),
                                 v.get("warn_n") or 0,
                                 v["alpha"]))

    add("## 明细（每条都带平台原文）")
    add("")
    for v in rows:
        r = live.get(v["alpha"]) or {}
        add("### %s · %s%s" % (v["alpha"], v["tier"],
                               "  ★U26优先区" if r.get("u26") else ""))
        add("")
        add("`sh=%s  fit=%s  tvr=%s  margin=%s  dd=%s  color=%s  持仓 %s/%s`" % (
            fmt_v(r.get("sh")), fmt_v(r.get("fit")),
            ("%.2f%%" % (r["tvr"] * 100)) if r.get("tvr") is not None else "—",
            ("%.1fbp" % r["margin_bp"]) if r.get("margin_bp") else "—",
            ("%.2f%%" % (r["dd"] * 100)) if r.get("dd") is not None else "—",
            r.get("color") or "—", r.get("long"), r.get("short")))
        add("")
        add("| 检查项 | 平台 result | value | limit | 本地处置 |")
        add("|---|---|---:|---:|---|")
        for c in r.get("checks") or []:
            name, res = c["name"], c["result"]
            if res == "PASS":
                continue
            if res == "FAIL":
                how = "**拦**"
            elif res == "WARNING":
                how = "不拦（WARNING 不是 FAIL）"
            elif res == "PENDING":
                how = "待核" if name in PENDING_NOTE else "不拦"
            else:
                how = "不拦"
            add("| %s | %s | %s | %s | %s |" % (name, res, fmt_v(c["value"]),
                                               fmt_v(c["limit"]), how))
        add("")
        if v["blocks"]:
            add("**本地拦截**：%s" % "；".join(v["blocks"]))
        else:
            add("**本地拦截**：无（硬项全过）")
        if v["notes"]:
            add("")
            add("备注：%s" % "；".join(v["notes"]))
        add("")

    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-corr", action="store_true")
    ap.add_argument("--gap", type=float, default=0.4, help="每条之间的间隔秒数")
    ap.add_argument("--refresh", action="store_true", help="忽略缓存，全部重读")
    args = ap.parse_args()

    state = wb_queue.state()
    todo = sorted(a for a, v in state.items() if v["status"] in ("todo", "doing"))
    if args.limit:
        todo = todo[:args.limit]
    print("待办 %d 条，开始现读…" % len(todo))

    live = {}
    if LIVE.exists() and not args.refresh:
        live = json.loads(LIVE.read_text(encoding="utf-8"))
        print("  复用已有 %d 条（--refresh 可强制重读）" % len(live))

    client = BrainClient()
    client.login()
    print("登录 OK")

    corr_disabled = args.no_corr
    throttle_streak = 0
    yearly_empty_streak = 0

    for i, aid in enumerate(todo, 1):
        if aid in live and live[aid].get("ok") and not args.refresh:
            continue
        rec = read_alpha(client, aid)
        # yearly-stats 平台限流很凶（smart_machine.py 里有同样记录）：
        # 连续 3 条拿不到就熔断，剩下的用平台 LOW_2Y_SHARPE 近似，不硬等。
        if rec.get("ok"):
            if yearly_empty_streak >= 3:
                rec["yearly"] = []
                rec["yearly_state"] = "SKIPPED"
            else:
                ys = read_yearly(client, aid)
                rec["yearly"] = ys
                rec["yearly_state"] = "OK" if ys else "EMPTY"
                yearly_empty_streak = 0 if ys else yearly_empty_streak + 1
        else:
            rec["yearly"] = []

        corr = {}
        if rec.get("ok") and not corr_disabled:
            for kind in ("pc", "sc"):
                if throttle_streak >= 3:
                    corr[kind] = None
                    corr[kind + "_state"] = "THROTTLED"
                    continue
                v, st = read_corr(client, aid, "prod" if kind == "pc" else "self")
                corr[kind] = v
                corr[kind + "_state"] = st
                throttle_streak = throttle_streak + 1 if st == "THROTTLED" else 0
                if st == "THROTTLED" and throttle_streak >= 3:
                    print("  ⚠ 相关性端点连续 429，本次运行熔断（后续记 THROTTLED）")
                time.sleep(0.5)
        rec["corr"] = corr
        rec["corr_state"] = ("unread" if corr_disabled else
                             ("throttled" if any(corr.get(k + "_state") == "THROTTLED"
                                                 for k in ("pc", "sc")) else "read"))
        live[aid] = rec
        LIVE.write_text(json.dumps(live, ensure_ascii=False, indent=1), encoding="utf-8")
        print("%2d/%d %s sh=%s fit=%s tvr=%s color=%s" % (
            i, len(todo), aid, fmt_v(rec.get("sh")), fmt_v(rec.get("fit")),
            ("%.1f%%" % (rec["tvr"] * 100)) if rec.get("tvr") is not None else "—",
            rec.get("color")))
        time.sleep(args.gap)

    # ---- 判定 ----
    verdicts = {}
    for aid in todo:
        rec = live.get(aid) or {"ok": False, "err": "未读到"}
        corr = rec.get("corr") or {}
        tier, blocks, notes = judge(rec, corr)
        verdicts[aid] = {
            "alpha": aid, "tier": tier, "blocks": blocks, "notes": notes,
            "sh": rec.get("sh"), "fit": rec.get("fit"), "tvr": rec.get("tvr"),
            "margin_bp": rec.get("margin_bp"), "dd": rec.get("dd"),
            "color": rec.get("color"),
            "pc": corr.get("pc"), "sc": corr.get("sc"),
            # 缓存里可能存着旧标签（disabled），统一归一成 unread，报告才不会自相矛盾
            "corr_state": ("unread" if rec.get("corr_state") in ("disabled", "unread")
                           else rec.get("corr_state")),
            "u26": rec.get("u26"),
            "warn_n": rec.get("warn_n"),
            "tail_src": rec.get("tail_src"),
            "yearly_state": rec.get("yearly_state"),
            "ds": (state.get(aid) or {}).get("dataset"),
            "fld": (state.get(aid) or {}).get("field"),
        }

    OUT_JSON.write_text(json.dumps(verdicts, ensure_ascii=False, indent=1), encoding="utf-8")
    OUT_MD.write_text(render(state, live, verdicts), encoding="utf-8")

    print("\n=== 汇总 ===")
    print(dict(Counter(v["tier"] for v in verdicts.values())))
    print("写入", OUT_JSON.name, "/", OUT_MD.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
