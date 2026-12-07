# -*- coding: utf-8 -*-
"""阈值唯一源（Single Source of Truth）。

🔴 纪律：任何脚本/批次**禁止自写门槛字面量**，一律 `from gate_thresholds import ...`。
   起因（11-07 复盘）：0.70 / 0.65 / 0.60 在不同地方混用，同一候选在不同脚本判定不一致；
   当天还在 PC=0.7044 上纠结「差 0.0044」——按内部闸 0.65 它根本不该进候选讨论。
   口径漂移是最隐蔽的自欺：每个脚本都"没错"，合起来却在说三件不同的事。

三层口径（来自社区实战复盘 G4/G5）
    平台硬门 PLATFORM  = 0.70  ← 只作对照，不能拿来当研究目标
    内部闸   INTERNAL  = 0.65  ← 候选进入讨论的门槛
    目标线   TARGET    = 0.60  ← 主动追求的水位

用法
    python gate_thresholds.py            # 打印全部阈值
    python gate_thresholds.py --selftest # 机器自检：确认无重复定义、无越界

⚠️ 适用范围（2026-11-28 用户审查后写明）
    本文件的 `judge()` 只服务 **foundation/ 手动研究链路**（`foundation/channels.py` 调它）。
    自动回测器的终审判定在 `tools/smart_policy.final_verdict`，那边按「平台结论优先」判，
    还带尾段年份、子区、杠杆等逻辑。**两条链路互不调用，口径本来就不一样**，
    所以不要拿这边的结论去覆盖那边的，也不要合并 —— 合并会把两套用途不同的阈值搅在一起。
"""
from __future__ import annotations

# ── 相关性 ──────────────────────────────────────────────────────────────
PLATFORM = {"PC": 0.70, "SC": 0.70, "PPC": 0.50}
INTERNAL = {"PC": 0.65, "SC": 0.65}
TARGET = {"PC": 0.60, "SC": 0.60}

# ── 基础指标 ────────────────────────────────────────────────────────────
SHARPE_MIN = 1.58
FITNESS_MIN = 1.0
SECOND_ORDER_MIN = (1.3, 0.8)  # 本地 Alpha Machine Notebook 的二阶研究线
TURNOVER_FLOOR = 0.01
# 换手上限：IND 最严（0.40），其余 0.70
TURNOVER_CAP = {"IND": 0.40, "DEFAULT": 0.70}

# ── 质量地板（不足 = 只入池，不占提交额度）─────────────────────────────
QUALITY_FLOOR = {"FITNESS": 1.5, "MARGIN_BP": 15.0}

# ── 子区硬门禁（11-07 实测）────────────────────────────────────────────
# GLB 三区各自 limit 1.0 且都是硬 FAIL；ASI 的 JPN 子区 limit 1.0 硬 FAIL
SUBREGION_CHECKS = {
    "GLB": ["LOW_GLB_AMER_SHARPE", "LOW_GLB_EMEA_SHARPE", "LOW_GLB_APAC_SHARPE"],
    "ASI": ["LOW_ASI_JPN_SHARPE"],
}
SUBREGION_LIMIT = 1.0
# IND / HKG 无子区门禁（实测确认）

# ── SUBU / ROBUST / LADDER ──────────────────────────────────────────────
SUBU_RATIO = {"IND": 0.295, "USA": 0.435}   # SUBU ≈ ratio × sharpe，仅作预估
ROBUST_MIN = 1.0
LADDER_MIN = 1.58

# ── 参数形态闸（帖子 G15）──────────────────────────────────────────────
PARAM_SHAPE = {
    "min_neighbors": 2,          # 每个常数至少 2 个邻点实测
    "spike_gap": 0.15,           # 尖峰型判定阈值 → 整档作废
    "identity_jump": 0.15,       # PC 邻域极差 ≥ 0.15 = 身份变更，换档须按新假设重走判别
    "reject_grid_max": True,     # 候选==网格最大点直接拒
}

# ── 同腿组闸（leg_guard.py 用）─────────────────────────────────────────
# 「交完一条还用同腿组 ⇒ 其余候选 SC 当场重算作废」：实测 0.56~0.70 → 0.72~0.91。
# 用字段集合的 Jaccard 近似「是不是同一腿」。
LEG_JACCARD_BLOCK = 0.50   # ≥ 此值 = 同一腿，禁止再发
LEG_JACCARD_WARN = 0.25    # ≥ 此值 = 近亲，只入池不优先

# ── 关系结构闸（帖子 G21）──────────────────────────────────────────────
RELATION = {
    "same_direction_30d_max": 3,  # 近 30 天同方向（region+delay+字段族）≥3 只 = FAIL
    "near_kin_jaccard": 0.85,     # 算子 Jaccard ≥ 0.85 = 近亲，只入池
}


def turnover_cap(region: str) -> float:
    return TURNOVER_CAP.get(region, TURNOVER_CAP["DEFAULT"])


def judge(checks: list[dict], region: str = "IND", use_internal: bool = True) -> dict:
    """按唯一源判定一组平台 checks。

    参数
        checks: 平台 `/alphas/{id}/check` 返回的 is.checks 列表
        region: 用于换手上限与子区门禁
        use_internal:
            True  = 按内部闸 0.65 判（**优选/主推**口径：够不够格进候选清单）
            False = 按平台硬门 0.70 判（**能不能交**的红线）
        🔴 两者用途不同，别混：
            `vR16xvzd` PC 0.6693 → 平台线 PASS（可交，已提交），内部线 FAIL（未达优选）
            内部闸比我们当前能力更严，用它筛「主推」而不是卡「能不能交」。
    返回
        {"verdict": "PASS"/"FAIL"/"PENDING", "fails": [...], "pendings": [...], "notes": [...]}
    """
    pc_line = (INTERNAL if use_internal else PLATFORM)["PC"]
    sc_line = (INTERNAL if use_internal else PLATFORM)["SC"]
    by_name = {c.get("name"): c for c in checks}

    fails, pendings, notes = [], [], []
    for c in checks:
        name, res = c.get("name"), c.get("result")
        val = c.get("value")
        if res in ("FAIL", "ERROR"):
            fails.append(f"{name}={val} (limit {c.get('limit')})")
        elif res == "PENDING":
            pendings.append(name)

    # 内部闸覆盖：平台只卡 0.70，我们主动用 0.65
    for key, line in (("PROD_CORRELATION", pc_line), ("SELF_CORRELATION", sc_line)):
        c = by_name.get(key)
        if c and c.get("value") is not None and c.get("result") == "PASS":
            if float(c["value"]) > line:
                fails.append(f"{key}={c['value']} > 内部闸 {line}")
                notes.append(f"{key} 过了平台硬门但没过内部闸 {line}")

    # 换手
    tvr = by_name.get("HIGH_TURNOVER") or {}
    if tvr.get("value") is not None and float(tvr["value"]) > turnover_cap(region):
        fails.append(f"HIGH_TURNOVER={tvr['value']} > {turnover_cap(region)}")

    # 子区
    for chk in SUBREGION_CHECKS.get(region, []):
        c = by_name.get(chk)
        if c and c.get("value") is not None and float(c["value"]) < SUBREGION_LIMIT:
            fails.append(f"{chk}={c['value']} < {SUBREGION_LIMIT}")

    verdict = "FAIL" if fails else ("PENDING" if pendings else "PASS")
    return {"verdict": verdict, "fails": fails, "pendings": pendings, "notes": notes}


def _selftest() -> None:
    assert PLATFORM["PC"] > INTERNAL["PC"] > TARGET["PC"], "PC 三层口径必须递减"
    assert PLATFORM["SC"] > INTERNAL["SC"] > TARGET["SC"], "SC 三层口径必须递减"
    assert turnover_cap("IND") == 0.40 and turnover_cap("HKG") == 0.70
    assert PARAM_SHAPE["spike_gap"] == PARAM_SHAPE["identity_jump"]
    # 平台线（能不能交）：0.7044 超 0.70 ⇒ FAIL；0.6693 过 0.70 ⇒ PASS
    r = judge([{"name": "PROD_CORRELATION", "result": "PASS", "value": 0.7044, "limit": 0.7}],
              use_internal=False)
    assert r["verdict"] == "FAIL", r
    r2 = judge([{"name": "PROD_CORRELATION", "result": "PASS", "value": 0.6693, "limit": 0.7}],
               use_internal=False)
    assert r2["verdict"] == "PASS", r2
    # 内部优选线（主推资格）：0.6693 未达 0.65 ⇒ 标 FAIL 并给出 note
    r3 = judge([{"name": "PROD_CORRELATION", "result": "PASS", "value": 0.6693, "limit": 0.7}],
               use_internal=True)
    assert r3["verdict"] == "FAIL" and r3["notes"], r3
    print("selftest OK：平台线拦 0.7044 / 放行 0.6693；内部优选线对 0.6693 提示继续优化")


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        _selftest()
    else:
        print("平台硬门 PLATFORM :", PLATFORM)
        print("内部闸   INTERNAL :", INTERNAL)
        print("目标线   TARGET   :", TARGET)
        print("换手上限 TURNOVER_CAP:", TURNOVER_CAP)
        print("质量地板 QUALITY_FLOOR:", QUALITY_FLOOR)
        print("子区门禁 SUBREGION_CHECKS:", SUBREGION_CHECKS)
        print("参数形态 PARAM_SHAPE:", PARAM_SHAPE)
        print("关系结构 RELATION:", RELATION)
