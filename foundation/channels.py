# -*- coding: utf-8 -*-
"""通道判定：同一个 Alpha 在 REGULAR / PP(PPAC) 下「能不能交」完全不同。

为什么单独一个文件
    2026-11 反复出现「这条 1.3 过了、那条 1.57 没过」的困惑，根因不是阈值漂移，
    而是**三条口径**：
        1) 通道不同：REGULAR 卡 Sharpe 1.58 + Fitness 1.0 + PC/SC 0.70；
           PP/PPAC 只要 Sharpe ≥ 1.0、PPC < 0.5、算子 ≤ 8、字段 ≤ 3、换手 1~70%，
           且 **Fitness / Turnover / 权重分布 / SUBU 仍须通过**；
           只有 ProdCorr（PC）与 IS-Ladder **豁免**。
           （2026-11-18 修正：旧文写「Fitness 豁免」是错的。官方任务书原文
             "Passes other submission criteria, including Fitness, Turnover,
              Weight Distribution, and the Sub-universe test"。
             旁证：mLaXLE5E 走 PP 时 PC 0.917 被降级为 WARNING，
             而 Fitness 1.25 仍是标准 PASS 行，未被豁免。）
        2) 主题命中：命中 Power Pool Theme 才允许走 PP 通道，否则 403
           （实测：RRejAZLb 全过但「Pure Power Pool submission does not match any
           Power Pool Theme」被拒）。
        3) 动态重算：PC/SC 是相对**当前生产池**算的。我们自己提交一条之后，
           同腿组其他候选的 SC 会当场作废（实测 0.5610~0.6982 → 0.7213~0.9141）。

调用约定
    checks 来自 GET /alphas/{id}/check 的 is.checks，形如
        {"name": "PROD_CORRELATION", "result": "PASS", "value": 0.7044, "limit": 0.7}
    metrics 用来补 checks 里没有的字段（PPC 常常 PENDING / 不在 checks 里）：
        {"sharpe": 1.66, "fitness": 1.05, "tvr": 0.2532, "n_ops": 3, "n_fields": 2,
         "ppc": 0.2276, "theme_matched": True}
"""
from __future__ import annotations

from gates import PLATFORM, judge, turnover_cap

# PPA 判据里出现的检查项（只有这些 FAIL 才算「进不了池」）
PPA_CHECKS = {
    "LOW_TURNOVER",
    "HIGH_TURNOVER",
    "LOW_SUB_UNIVERSE_SHARPE",
    "LOW_ROBUST_UNIVERSE_SHARPE",
    "LOW_ROBUST_UNIVERSE_RETURNS",
    "LOW_INVESTABILITY",
    "CONCENTRATED_WEIGHT",
    "DATA_DIVERSITY",
    # 2026-11-18 修正：官方原文明确 Fitness 属于 PP 通道必须通过的项，
    # 旧记录「PPAC 豁免 LOW_FITNESS」是错的（见 alpha_types.md）。
    "LOW_FITNESS",
    # 2026-11-16 新增：PPC 才是 PP 通道的真闸门（<0.50），此前漏判导致 PPAC 恒为 PENDING
    "POWER_POOL_CORRELATION",
}

# PP / PPAC 的硬门槛
PP_GATE = {
    "SHARPE_MIN": 1.0,
    "FITNESS_MIN": 1.0,
    "PPC_MAX": 0.50,
    "TVR_MIN": 0.01,
    "TVR_MAX": 0.70,
    "N_OPS_MAX": 8,
    "N_FIELDS_MAX": 3,
}

# 失败原因枚举（写进 ledger 的 reason_code 只能用这些，方便 group by）
REASON_CODES = (
    "LOW_SHARPE", "LOW_FITNESS", "LOW_2Y", "LOW_ROBUST", "LOW_SUBU", "IS_LADDER",
    "PC", "SC", "PPC", "TURNOVER", "CONCENTRATION", "THEME_MISS", "UNITS",
    "FIELD_MISSING", "NO_SIGNAL", "PENDING", "OTHER",
)

# 平台检查项名 → reason_code 的映射
_NAME_TO_REASON = {
    "LOW_SHARPE": "LOW_SHARPE",
    "LOW_FITNESS": "LOW_FITNESS",
    "LOW_2Y_SHARPE": "LOW_2Y",
    "LOW_ROBUST_UNIVERSE_SHARPE": "LOW_ROBUST",
    "LOW_ROBUST_UNIVERSE_RETURNS": "LOW_ROBUST",
    "LOW_SUB_UNIVERSE_SHARPE": "LOW_SUBU",
    "IS_LADDER_SHARPE": "IS_LADDER",
    "PROD_CORRELATION": "PC",
    "SELF_CORRELATION": "SC",
    "POWER_POOL_CORRELATION": "PPC",
    "HIGH_TURNOVER": "TURNOVER",
    "LOW_TURNOVER": "TURNOVER",
    "CONCENTRATED_WEIGHT": "CONCENTRATION",
    "MATCHES_THEMES": "THEME_MISS",
    "UNITS": "UNITS",
}

CHANNEL_DESC = {
    "REGULAR": "常规通道：全部检查项 FAIL 即挂；Sharpe 1.58 / Fitness 1.0 / PC·SC 0.70",
    "PP": "Power Pool：Sharpe≥1.0 + Fitness≥1.0 + PPC<0.5 + 算子≤8 + 字段≤3 + 换手1~70% + 主题命中；只豁免 PC/Ladder",
    "PPAC": "Power Pool Alpha Competition：与 PP 同口径，额外要求 ATOM（单数据集）",
}


def _name2reason(name: str) -> str:
    return _NAME_TO_REASON.get(name, "OTHER")


def assess_channel(checks: list[dict], channel: str = "REGULAR", region: str = "USA",
                   metrics: dict | None = None) -> dict:
    """按通道判定一个 Alpha 能否提交。

    返回
        {
          "channel": "REGULAR",
          "verdict": "PASS" | "FAIL" | "PENDING",
          "can_submit": bool,        # 是否满足该通道的硬条件（PENDING 时为 None）
          "reason_codes": [...],     # 供 ledger 聚合
          "fails": [...],            # 人读
          "notes": [...],
        }
    """
    metrics = metrics or {}
    channel = channel.upper()
    if channel not in CHANNEL_DESC:
        raise ValueError(f"未知通道 {channel}，可选 {list(CHANNEL_DESC)}")

    # 🔴 空 checks 绝不能判 PASS —— 这是「读不到 ≠ 零 FAIL」的代码化。
    #    模拟刚完成时平台还没算检查项，此时 fails 为空是**假象**。
    if not checks:
        return {"channel": channel, "verdict": "PENDING", "can_submit": None,
                "reason_codes": ["PENDING"], "fails": [],
                "pendings": ["CHECKS_NOT_READY"],
                "notes": ["checks 为空：平台尚未计算检查项 ⇒ 不能判 PASS"]}

    fails: list[str] = []
    notes: list[str] = []
    codes: list[str] = []
    pendings: list[str] = []

    def add(code: str, msg: str):
        if code not in codes:
            codes.append(code)
        fails.append(msg)

    # ── 1. 平台 checks 本体 ────────────────────────────────────────────
    by_name = {c.get("name"): c for c in checks}
    if channel == "REGULAR":
        j = judge(checks, region=region, use_internal=False)
        for name, c in by_name.items():
            if c.get("result") in ("FAIL", "ERROR"):
                add(_name2reason(name), f"{name}={c.get('value')} (limit {c.get('limit')})")
        pendings = j["pendings"]
        notes.extend(j["notes"])
    else:
        # PP / PPAC：只看 PPA 名单；名单外的 FAIL（Fitness / ProdCorr / Ladder）不算
        for name, c in by_name.items():
            if name in PPA_CHECKS and c.get("result") in ("FAIL", "ERROR"):
                add(_name2reason(name), f"[PPA] {name}={c.get('value')} (limit {c.get('limit')})")
            elif name not in PPA_CHECKS and c.get("result") == "FAIL":
                notes.append(f"{name} FAIL 但不在 PPA 判据内 ⇒ PP 通道豁免")
            # 名单外的 PENDING（典型是 PROD_CORRELATION）不阻塞 PP 判定
            if c.get("result") == "PENDING" and name in PPA_CHECKS:
                pendings.append(name)

    # ── 2. PP 专属的数值门槛（checks 里不一定有，从 metrics 补）──────
    if channel in ("PP", "PPAC"):
        sh = metrics.get("sharpe")
        if sh is not None and float(sh) < PP_GATE["SHARPE_MIN"]:
            add("LOW_SHARPE", f"Sharpe {sh} < {PP_GATE['SHARPE_MIN']}（PP 通道线）")

        fit = metrics.get("fitness")
        if fit is not None and float(fit) < PP_GATE["FITNESS_MIN"]:
            add("LOW_FITNESS", f"Fitness {fit} < {PP_GATE['FITNESS_MIN']}（PP 通道也要过）")

        ppc = metrics.get("ppc")
        if ppc is None:
            # 从 checks 里补：平台返回的检查名是 POWER_POOL_CORRELATION
            c = by_name.get("POWER_POOL_CORRELATION")
            if c is not None and c.get("value") is not None:
                ppc = c.get("value")
        if ppc is None:
            # 注意：PPC ≠ PC。PPC 是 Power Pool 自身相关性，通常在提交页显示
            notes.append("PPC 未读到 ⇒ 该条不能判「可入池」，按 PENDING 处理")
            pendings.append("PPC")
        elif float(ppc) >= PP_GATE["PPC_MAX"]:
            add("PPC", f"PPC {ppc} ≥ {PP_GATE['PPC_MAX']}（真闸门）")

        n_ops = metrics.get("n_ops")
        if n_ops is not None and int(n_ops) > PP_GATE["N_OPS_MAX"]:
            add("OTHER", f"算子 {n_ops} > {PP_GATE['N_OPS_MAX']}（PP 通道上限）")

        n_fields = metrics.get("n_fields")
        if n_fields is not None and int(n_fields) > PP_GATE["N_FIELDS_MAX"]:
            add("OTHER", f"字段 {n_fields} > {PP_GATE['N_FIELDS_MAX']}（PP 通道上限）")

        tvr = metrics.get("tvr")
        if tvr is not None:
            if not (PP_GATE["TVR_MIN"] <= float(tvr) <= PP_GATE["TVR_MAX"]):
                add("TURNOVER", f"换手 {tvr} 不在 {PP_GATE['TVR_MIN']}~{PP_GATE['TVR_MAX']}")

        theme = metrics.get("theme_matched")
        if theme is False:
            add("THEME_MISS", "未命中任何 Power Pool Theme ⇒ 纯 PP 提交会 403")
        elif theme is None:
            notes.append("主题命中未知 ⇒ 交前必须看提交页 MATCHES_THEMES")

    # ── 3. 结论 ────────────────────────────────────────────────────────
    if fails:
        verdict = "FAIL"
    elif pendings:
        verdict = "PENDING"
    else:
        verdict = "PASS"
    can_submit = None if verdict == "PENDING" else (verdict == "PASS")

    return {
        "channel": channel,
        "verdict": verdict,
        "can_submit": can_submit,
        "reason_codes": codes,
        "fails": fails,
        "pendings": sorted(set(pendings)),
        "notes": notes,
    }


def compare(checks: list[dict], region: str = "USA", metrics: dict | None = None) -> str:
    """同一组 checks 在三个通道下的对比（人类看的诊断输出）。"""
    lines = []
    for ch in ("REGULAR", "PP", "PPAC"):
        r = assess_channel(checks, ch, region, metrics)
        lines.append(
            f"{ch:<8} {r['verdict']:<8} "
            f"{'可交' if r['can_submit'] else ('待核' if r['can_submit'] is None else '不可交'):<5} "
            f"{','.join(r['reason_codes']) or '-'}"
        )
    return "\n".join(lines)


def _selftest() -> None:
    # 典型的「REGULAR 挂、PP 过」：Sharpe 1.66 / fitness 1.05 / IS_LADDER FAIL
    checks = [
        {"name": "LOW_SHARPE", "result": "PASS", "value": 1.66, "limit": 1.58},
        {"name": "LOW_FITNESS", "result": "PASS", "value": 1.05, "limit": 1.0},
        {"name": "IS_LADDER_SHARPE", "result": "FAIL", "value": 1.33, "limit": 1.58},
        {"name": "MATCHES_THEMES", "result": "PASS", "value": None, "limit": None},
        {"name": "PROD_CORRELATION", "result": "PENDING", "value": None, "limit": 0.7},
    ]
    r = assess_channel(checks, "REGULAR", "USA")
    assert r["verdict"] == "FAIL" and "IS_LADDER" in r["reason_codes"], r

    r2 = assess_channel(checks, "PP", "USA",
                        {"sharpe": 1.66, "tvr": 0.2532, "n_ops": 4, "n_fields": 2,
                         "ppc": 0.21, "theme_matched": True})
    assert r2["verdict"] == "PASS", r2

    r3 = assess_channel(checks, "PP", "USA",
                        {"sharpe": 1.66, "tvr": 0.2532, "n_ops": 4, "n_fields": 2,
                         "ppc": 0.21, "theme_matched": False})
    assert r3["verdict"] == "FAIL" and "THEME_MISS" in r3["reason_codes"], r3
    print("channels selftest OK：同一组 checks → REGULAR FAIL / PP PASS / 无主题 403")
    print(compare(checks, "USA", {"sharpe": 1.66, "tvr": 0.2532, "n_ops": 4,
                                  "n_fields": 2, "ppc": 0.21, "theme_matched": True}))


if __name__ == "__main__":
    _selftest()
