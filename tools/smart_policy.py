# -*- coding: utf-8 -*-
"""Smart Machine 策略层：只做判断，不触网、不读写文件，可离线测试。

为什么重写（2026-11-23 复盘 Alpha Machine 4,124 条结果）
  1. PC 是唯一真正的瓶颈（lessons §10.1：USA analyst_consensus 1,824 条只过 1 条 PC），
     但旧机器一条 PC 读数都没拿到（/check 首次只回 Retry-After）。
     新机器：FULL 确认后就走 /correlations/prod 读 PC（不占模拟槽），**只读不淘汰**——
     一阶只负责找信号，后续调整可能把 PC 调过（用户 2026-11-23）。
     PC>0.70 时只上 WorkBuddy 实测有效的杠杆（2026-11-23 us449–us461）：
       ① 同族零占用兄弟字段：operating_cashflow_stability_factor_4→_2，PC 0.7559→0.6000（最大一刀）
       ② 中性化 SUBINDUSTRY→STATISTICAL：label 族 0.8276→0.7388（−0.089）
       ③ 分组变细：0.7388→0.7147（−0.024，只在分组阶段顺带）
       ④ 不同维度字段加腿（同数据集、不同词干）：us453 四条 0.65~0.69 PASS，但 Sharpe 摊薄到 ~2.0
     实测无效或反向、不再使用：CROWDING（0.72→0.93）、decay/truncation（±0.01）、换宇宙（信号崩）、
       换择时门、ts_decay_linear 平滑（0.69→0.74）、算子替换 ts_scale/ts_quantile/ts_rank（pc_weapons §5 反升）、
       同族多腿（label 20/60/5 日相加，地板 0.7145 不破）。
     每个杠杆变体都读 PC，效果写进 pc_effects.jsonl，下次按实测排序。
     PC 只在终审当硬门；终审只差相关性时加一次「不同维度」的腿，仍不过交 WorkBuddy。
  2. 历史上分组层、门控层平均拉低 fitness（group_rank 28 个分支全部为负，
     多数 trade_when 门控 −0.4~−2.0）。新机器用历史先验 + UCB 只挑命中率最高的少数分支。
  3. 换手 15–30% 改为软偏好：能过 PC 是主目标，主题命中只加分。
  4. 伪影（|Sharpe|>5、|Fitness|>4、持仓<100）直接隔离，不再当种子（news7 nws7_area 教训）。
  5. QUICK 只判方向和量级（lessons §11），任何进入候选的结论都来自 FULL。

依据
  官方 machine_lib / PPT 第 9–11、33–37 页：一次只加一维、负 Sharpe 取反、decay 阶梯、
  三阶零通过就换数据集而不是硬调参（第 40 页）。
  foundation/pc_weapons.md、correlations.md、lessons.md §10–12。
  AI打工人 _outcome_2026-09-28：唯一过 PC 的 QPbKqAWw margin 183bp / 换手 11.5% / fitness 2.05
  ⇒ 排序把 margin 计入，换手带只作软约束。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time

try:  # 阈值唯一源
    from gates import FITNESS_MIN, PLATFORM, SHARPE_MIN
except ImportError:  # 离线测试兜底，数值与 foundation/gates.py 一致
    SHARPE_MIN, FITNESS_MIN = 1.58, 1.0
    PLATFORM = {"PC": 0.70, "SC": 0.70, "PPC": 0.50}

# ── 门槛 ──────────────────────────────────────────────────────────────
SEED_QUICK = (1.2, 0.6)        # 一阶 QUICK 入围（官方 notebook 一阶线）
# 用户 2026-11-25：一阶 Sharpe ≥ 1.2 且 Fitness ≥ 0.8 就是有信号，必须升阶调优，不能丢。
# 实测这类种子 FULL 后 Sharpe 中位数 1.9 → 1.17、Fitness → 0.56，原来会被直接判 QUICK 假象。
STRONG_QUICK = (1.2, 0.8)

# 🔴 2026-11-28：**进终审的门槛 ≠ 平台提交线**，这两件事以前被混成一条。
# 起因（用户审查）：`final_eligible` 原来用 prof("pass", (1.58, 1.0)) 当进门线，于是
#   `kq8leanO`（Sharpe 1.43 / Fit 1.29 / 换手 2.5% / margin 81bp / 零 FAIL）这种
#   平台其实收的货，连终审都进不去，被判 EXHAUSTED 直接丢进 WorkBuddy 队列。
# 而实测 `LOW_SHARPE`（限 1.58）在平台上多数是 **WARNING 不是 FAIL**：
#   已提交并 ACTIVE 的 alpha 里 8 条 Sharpe 只有 1.03~1.57（GLB/GBR/IND/DEU/HKG 全 WARNING）。
# ⇒ 进终审只问「值不值得花相关性检查」，用 USABLE_FULL(1.0/0.5)；能不能交由平台 checks 决定。
# 代价要认：进终审的家族会变多，PC/SC/detail 检查请求跟着变多（都是 GET，不耗模拟额度）。
FINAL_MIN = (1.0, 0.5)

# 🔴 2026-11-28（用户 P3：HKG/IND 的低 Sharpe FIT 也要能提交）
# 平台的 LOW_SHARPE(1.58) / LOW_FITNESS(1.0) 在**非 USA 区只给 WARNING，不当 FAIL**。
# 实证（tools/_probe_hk_ind.py，全部是已提交并 ACTIVE 的 alpha）：
#   HKG ZYmpXAKn  sh=1.14 fit=0.46  LOW_SHARPE / LOW_FITNESS / CONCENTRATED_WEIGHT 三项全 WARNING → 平台收了
#   HKG 88PP3pZz  sh=1.03 fit=0.75  同上
#   DEU e7bJK56J  sh=1.15 fit=0.82  WARNING
#   GBR A10rrAne  sh=1.42 fit=0.79  WARNING
#   KOR MP1eYPkn  sh=1.54 fit=1.33  WARNING
# 而且这 5 个地区 6 项 REQUIRED_CHECKS 一项不缺 —— 说明卡住它们的不是平台，是我们自己的
# `usable()`（fit 0.46 < 0.5 直接判不合格），于是「平台其实收」的货连终审都进不去。
# 小池股票少、截面离散度高，Sharpe/Fitness 天然上不去；用 USA 的线卡死等于永远不交。
# ⇒ 进终审的门槛按地区分：USA 用 FINAL_MIN，其余地区用 FINAL_MIN_SMALL。
#   注意这只放宽「进终审」，终审本身仍然只看平台 checks（WARNING 不进 fails）。
FINAL_MIN_SMALL = (0.8, 0.3)

# ── 规则档（2026-11-25）：regular = USA 主线；power_pool = ASI/D1 Power Pool 主题 ─────────────
# 一个进程只跑一个计划，计划的 plan.json 里写 "profile"，SmartMachine 启动时调 set_profile。
PROFILES = {
    "regular": {"kind": "regular"},
    "power_pool": {
        "kind": "power_pool",
        "seed": (1.0, 0.5),           # PP 只要 IS Sharpe ≥ 1.0，一阶线跟着降
        "strong": STRONG_QUICK,
        "usable": (0.8, 0.3),
        "pass": (1.0, 0.5),           # Fitness 放宽到多少官方没写数，先用 0.5
        "near": (0.9, 0.4),
        "pc_gate": False,             # PP 放宽 PROD_CORRELATION：只记录
        "ignore_checks": ("LOW_SHARPE", "LOW_FITNESS", "PROD_CORRELATION"),   # 这些是 Regular 的线
        "max_ops": 8, "max_fields": 3,
        "groups": ("country", "exchange", "market", "industry", "sector", "subindustry",
                   "densify(group_cartesian_product(industry,country))"),
        "group_ops": ("group_rank", "group_zscore"),
        "neutralizations": ("COUNTRY", "INDUSTRY"),   # 官方：STATISTICAL 容易挂 Robust Universe
        # ── 2026-11-27 按 Workshop 03 §03 换成官方紧凑模板 ─────────────────────────
        # 为什么换：原来这三条是 group_rank(裸值/ts_rank/ts_delta(ts_zscore)) 的组合，
        # 实测日本稳健性 67 次全挂（中位 0.40 / 最高 0.98，门槛 1.0）。
        # Workshop 03 给出的官方模板是专门为过 Robust(90%) + JPN(≥1.0) 设计的，
        # 且都在 PP 限制内（≤8 算子 / ≤3 字段）：
        #   T1 盈利能力效率 4 算子 2 字段：同币种相除消除汇率扭曲 + country 分组照顾日本
        #   T2 双 country z-score 5 算子 1 字段：时序算子前先做组内标准化，Robust 子集上分布更稳
        #   T3 分析师修正动量 3 算子 1 字段：analyst69 是 ASI 最高倍率(1.5x)，且不受日本弱动量影响
        "first_shapes": (
            # T3：分析师修正动量（3 算子）—— 最稳，放第一条
            "group_rank(ts_rank(ts_delta({w},20),120),country)",
            # T2：双 country z-score（5 算子）—— 专为 Robust 设计。
            # 注意 {w} 已经是 winsorize(ts_backfill(F,120),std=4)，不要再套 ts_backfill，否则变成
            # ts_backfill(winsorize(ts_backfill(F,120))) 的双层嵌套（多花算子且无意义）。
            "winsorize(group_zscore(ts_rank(group_zscore({w},country),20),country),std=4)",
            # T1 的简化版：252 日 efficiency trend（4 算子，抵消汇率）
            "group_rank(ts_delta(ts_zscore({w},252),252),country)",
        ),
        # 排序偏好区间（官方 Workshop 03）：Robust 门槛是自身 Sharpe 的 90%，
        # 超过 2.3 之后按超出量扣分，别把排序推向必挂 Robust 的高 Sharpe。
        "sharpe_sweet": (1.2, 2.3),
        # 官方 Workshop 03 的名字：LOW_ROBUST_UNIVERSE_SHARPE / LOW_ASI_JPN_SHARPE；按名字片段认，缺了就不判 READY
        "required_patterns": ("ROBUST_UNIVERSE", "JPN"),
        "submit_check": True,         # 终审再读 /alphas/{id}/check（提交检查，只读不提交）
        "early_check": True,          # FULL 确认后马上读一次提交检查，挂日本/Robust 就按 Workshop 03 第 05 节对症试
    },
}
PROFILE = dict(PROFILES["regular"])


def set_profile(profile):
    global PROFILE  # noqa: PLW0603
    if isinstance(profile, dict):
        PROFILE = {**PROFILES.get(profile.get("kind", "regular"), {}), **profile}
    else:
        PROFILE = dict(PROFILES.get(profile or "regular", PROFILES["regular"]))
    return PROFILE


def prof(key, default=None):
    return PROFILE.get(key, default)


EXEMPT_OPS = {"ts_backfill", "group_backfill"}
_OP_TOKENS = re.compile(r"'[^']*'|\"[^\"]*\"|[A-Za-z_][A-Za-z0-9_]*|\d+\.?\d*|==|!=|<=|>=|[-+*/<>^(),=]|\S")


def count_ops(expr):
    """Power Pool 算子数：函数调用（ts_backfill/group_backfill 不算）+ 四则/比较运算（负号也算，负数字面量不算）。"""
    toks = _OP_TOKENS.findall(expr or "")
    n = 0
    for i, t in enumerate(toks):
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        prev = toks[i - 1] if i else ""
        if re.match(r"[A-Za-z_]", t) and nxt == "(":
            n += t not in EXEMPT_OPS
        elif t in ("+", "*", "/", "^", "<", ">", "<=", ">=", "==", "!="):
            n += 1
        elif t == "-":
            n += not (re.match(r"\d", nxt) and prev in ("(", ",", "=", ""))
    return n


def count_fields(expr):
    """Power Pool 字段数：不同的数据字段（pv1 分组字段 country/sector/... 不算）。"""
    return len(field_identifiers(expr or "") - SUPPORT_FIELDS)


def pp_ok(expr):
    if not prof("max_ops"):
        return True
    return count_ops(expr) <= prof("max_ops") and count_fields(expr) <= prof("max_fields", 99)


def group_arms():
    if not prof("groups"):
        return GROUP_ARMS
    return tuple(f"group|{op}|{g}" for op in prof("group_ops", GROUP_OPS) for g in prof("groups"))

# ── 近两年救援（2026-11-24 加）─────────────────────────────────────────
# 为什么加：一阶只比**全期** Sharpe，而全期 Sharpe 被 2014-2018 严重抬高。
# 实测 33 个族：Pearson(|全期Sh|, 近两年均值) = −0.251、Spearman = −0.133
# ⇒ 一阶筛对「近两年还活着」几乎没有信息量，甚至轻微反向。
# 反例（都被原规则判 NO_SEED，后来做出 Sharpe 1.73 的候选）：
#   retained_earnings_3   全期 0.54 / 近两年 1.25
#   revenue_annual12     全期 0.37 / 近两年 1.08
# 正例（原规则放进来但近两年已死）：
#   global_percentile_acquisition_likelihood 全期 1.06 / 2023 −0.03
# 所以保留原门槛，另开一条「近两年」通道；但必须限量，否则 6,000 个字段会灌爆 FULL 槽。
RECENT_SEED = (1.0, 0.3)       # 近两年均值下限、近两年单年下限（同时用）、全期 |Sharpe| 下限
RECENT_CAP = None              # 每天最多救援几个族：None = 不限（用户 2026-11-24：每天 5000 次回测用不完，不设上限）
RECENT_PER_DATASET = None      # 同数据集最多救援几个族：None = 不限；需要时在 ctx 里传 recent_cap / recent_per_dataset
USABLE_FULL = (1.0, 0.5)       # FULL 读数仍值得继续的下限
# ── 厚 margin 慢信号通道（2026-11-28，用户定「让回测器按我的想法测字段」）─────────────
# 为什么加：账号目标是「指标刚好够 + PC 低」，而 PC 最低的象限是「慢变量、margin 厚、换手低」，
# 恰恰是 Sharpe 上不去的那些。实测本次 9997 条一阶里 margin>=60bp 且换手<=10% 的有 192 条，
# 其中 59 个家族被 NO_SEED 直接丢掉 —— 它们 Sharpe 只有 0.7~1.1，但 Fitness 已经 0.7~1.4。
# 而 pv/model 那类快变量（Sharpe 容易上 1.5）已证明 PC 全超线（0.70~0.92）。
# 口径：|Sharpe| >= 0.9 且 |margin| >= 60bp 且换手 <= 10% ⇒ 也算种子，进 PC_WAIT 继续调。
THICK_SEED = (0.9, 60.0, 0.10)
NEAR_MISS = (1.3, 0.8)         # 交给 WorkBuddy 的近失线（官方二阶线）
PC_OK = PLATFORM["PC"]         # 0.70 平台硬门：超过要靠 Sharpe 好 10% 豁免
PC_GOOD = 0.50                 # 0.50 可交线（用户 2026-11-28 定）：PC 低才值钱，VF 与 PC 深度负相关
                               # 0.5~0.7 = 能过但不值钱（标 PC_THIN，交的时候优先跳过）
                               # 账号现状：129 条已交、平均 PC 0.72、Used Data Fields 仅 227 ⇒ 池子同质
                               # 拉到平均 0.65 需新增 36 条 PC<=0.40；拉到 0.60 需 77 条（见总纲 P41）
SC_OK = PLATFORM["SC"]
TVR_BAND = (0.15, 0.30)        # 主题带：软偏好
TVR_MAX = 0.70
ANOMALY_SHARPE = 5.0
ANOMALY_FITNESS = 4.0
MIN_POSITIONS = 100            # 官方 get_alphas：多空合计 >100 才收
DATASET_DRY = 12               # 同数据集 N 个字段零种子 ⇒ 跳过（PC 不参与封库）
# 免费池（Alphas=0）单独一档：不占额度，多试几十个的成本≈0。
# 2026-11-28 实测：共用 12 会让 2449 个免费字段里 2204 个被整库跳过（FREE_DATASET_DRY 2204），
# 真正跑的只有 244 个。放宽到 60 给它公平机会；同一条库仍会被封，只是慢一些。
DATASET_DRY_FREE = 60
LEG_MAX = 3                    # 加腿阶段最多几个腿
TERMINAL = {"OK", "REUSED", "PERMANENT", "UNVERIFIED", "BLACKLISTED", "SKIPPED"}
VALID = {"OK", "REUSED"}

# 已知 model 类数据集名特征（STATE §2：不跑 model）。只匹配数据集 id。
MODEL_LIKE = re.compile(r"(model|(^|_)dl(_|$)|cnn|chart|pred|neural|deep|(^|_)ml(_|$))", re.I)

# ── 分支库（与 machine_refine 写法一致，保证跨批次判重键能对上）──────────
GROUPS = (
    "market", "sector", "industry", "subindustry",
    "bucket(rank(cap),range='0.1, 1, 0.1')",
    "bucket(rank(assets),range='0.1, 1, 0.1')",
    "bucket(group_rank(cap,sector),range='0.1, 1, 0.1')",
    "bucket(group_rank(assets,sector),range='0.1, 1, 0.1')",
    "bucket(rank(ts_std_dev(returns,20)),range='0.1, 1, 0.1')",
    "bucket(rank(close*volume),range='0.1, 1, 0.1')",
    "pv13_h_min2_3000_sector", "pv13_r2_min2_3000_sector",
    "pv13_h_min2_focused_pureplay_3000_sector", "pv13_hierarchy23_sector",
)
BASIC_GROUPS = set(GROUPS[:4])
# 2026-11-26：补 group_neutralize。官方 machine_lib.get_group_second_order_factory 用三个
#   group 算子（group_neutralize / group_rank / group_zscore），我们原来只有后两个。
#   group_neutralize 做的是「组内去均值」（残差化），与 rank/zscore 的「组内重排」是不同机制：
#   实测 168 条配对里 group_zscore 中位 Δ=+0.020 / 变好 55%，group_rank Δ=0.000 / 变好 49%
#   ⇒ 保留两个，新加的 neutralize 作为第三种机制参与 UCB 选臂（不额外增加每族条数）。
GROUP_OPS = ("group_zscore", "group_rank", "group_neutralize")
GATES = (
    "ts_corr(close,volume,5) < 0",
    "ts_corr(close,volume,20) < 0",
    "group_rank(ts_std_dev(returns,60),sector) > 0.7",
    "ts_arg_max(close,5) == 0",
    "ts_regression(returns,ts_step(20),20,lag=0,rettype=2) > 0",
    "ts_mean(volume,10) > ts_mean(volume,60)",
    "ts_arg_min(volume,5) > 3",
    "ts_arg_max(volume,5) == 0",
    "ts_std_dev(returns,5) > ts_std_dev(returns,20)",
    "ts_regression(returns,ts_step(5),5,lag=0,rettype=2) > 0",
)
GROUP_ARMS = tuple(f"group|{op}|{g}" for op in GROUP_OPS for g in GROUPS)
# 平仓条件（PPT 三阶：20 开仓 × 2 平仓）。"-1" = 永不主动平仓（老分支键不变，历史命中率照用）；
# "stop" = 单日涨跌超 10% 平仓（2026-11-25 加，键为 gate|<开仓>|stop）
GATE_EXITS = {"": "-1", "stop": "abs(returns) > 0.1"}
GATE_ARMS = tuple(f"gate|{g}" for g in GATES) + tuple(f"gate|{g}|stop" for g in GATES)
GATE_K = 3                     # 每个家族试几个门控（用户 2026-11-25：不再只在换手超带时才试）

# ── 2026-11-26 实测修正：门控只在「换手过高」时才试 ───────────────────────
# 依据：168 条 wave_*_timing 批、42 个门控、同字段配对 ΔSharpe（门控 vs 不门控）：
#   ΔSharpe 中位数为正的门控： 0 个 / 42
#   ΔFitness 中位数为正的门控： 1 个 / 42（最好的 ts_corr(close,volume,5)<0 也只有 −0.06）
#   最差的一批（ts_regression / ts_arg_max(close)）ΔSharpe −1.2 ~ −1.5
# 结论：无差别撒门控 = 每族净亏 3 条 FULL。而门控真正的作用是「压换手」——
#   换手在带内（15~30%）时不试；只有换手 > TVR_MAX 或超出带的上沿才试，
#   且只试唯一接近 0 的那个：ts_corr(close,volume,5) < 0。
GATE_GOOD = ("ts_corr(close,volume,5) < 0",)
GATE_TRIGGER_TVR = None        # None = 用 ctx 的 band 上沿；设数字则用它（0.30 → 带内不试）
NEUTRALIZATIONS = ("STATISTICAL",)   # CROWDING 实测 PC +0.2（us449），删除
WINDOW_NEIGHBORS = {3: (5,), 5: (3, 10), 10: (5, 22), 22: (10, 44), 44: (22, 66),
                    66: (44, 120), 120: (66, 240), 240: (120,), 252: (120, 504)}
SIBLINGS_MAX = 2
PC_LEVER_PREFIXES = ("pc_lever", "neut_statistical")


AUTO_LEVERS = ("sibling", "neut_statistical", "leg")   # 参与按数据集降频的调法
SHAPES_MAX = 2                                        # 简报里 AI 追加的一阶形态上限
DIRECTIVE_OPS = {
    "exclude_field": ("field",), "skip_dataset": ("dataset",), "prioritize_dataset": ("dataset",),
    "inject": ("dataset", "field", "exprs"), "disable_lever": ("lever",), "enable_lever": ("lever",),
    "lever_result": ("lever", "pc_before", "pc_after"), "arm_result": ("arm", "ok"),
    "handoff_done": ("family",), "pause": (), "resume": (), "slots": ("value",),
    "add_fields": ("fields",),     # 把计划外的字段插到主计划最前面（例如试水没碰过的类别）
}
ADD_FIELDS_MAX = 2000


def disabled(ctx):
    return ctx.get("disabled") or set()


def lever_allowed(lever, family, ctx):
    if lever in disabled(ctx):
        return False
    if lever in (ctx.get("enabled") or ()):
        return True
    evidence = ctx.get("lever_by_dataset", {}).get(family["dataset"], {}).get(lever, {})
    count = evidence.get("n", 0)
    if count < 5 or evidence.get("pass", 0) or evidence["drop"] / count >= 0.01:
        return True
    sample = hashlib.sha256(f"{family['dataset']}|{family['field']}|{lever}".encode()).digest()
    return int.from_bytes(sample[:4], "big") % 5 == 0


def family_of(field, brief=None):
    """语义族：AI 简报优先，没有简报才退回字段名词干（词干会把语义同族认成不同族）。"""
    for name, fields in ((brief or {}).get("families") or {}).items():
        if field in fields:
            return name
    return "stem:" + stem(field)


def same_signal(a, b, brief=None):
    if a == b:
        return True
    return any(a in group and b in group for group in (brief or {}).get("same_signal") or [])


def brief_shapes(brief, field, ftype):
    """简报里的一阶形态：模板用 {w} 代表包好的字段，只对指定族生效。"""
    out = []
    fam = family_of(field, brief)
    for shape in ((brief or {}).get("shapes") or [])[:SHAPES_MAX]:
        if shape.get("families") and fam not in shape["families"]:
            continue
        expr = shape["template"].replace("{w}", wrapped_field(field, ftype))
        out.append({"expr": expr, "mechanism": f"ai_{shape['name']}", "probe": f"ai_{shape['name']}"})
    return out


def validate_brief(brief, known_fields=None):
    """返回错误列表（空 = 可用）。known_fields=None 时不检查字段是否存在。"""
    errors = []
    if not isinstance(brief, dict) or not brief.get("dataset"):
        return ["缺少 dataset"]
    fams = brief.get("families") or {}
    if not isinstance(fams, dict):
        errors.append("families 必须是 {族名: [字段]}")
        fams = {}
    seen = {}
    for name, fields in fams.items():
        if not isinstance(fields, list):
            errors.append(f"族 {name} 必须是字段列表")
            continue
        for f in fields:
            if f in seen:
                errors.append(f"字段 {f} 同时属于 {seen[f]} 和 {name}")
            seen[f] = name
            if known_fields is not None and f not in known_fields:
                errors.append(f"字段 {f} 不在该数据集目录里")
    for group in brief.get("same_signal") or []:
        if not isinstance(group, list) or any(g not in fams for g in group):
            errors.append(f"same_signal {group} 引用了不存在的族")
    shapes = brief.get("shapes") or []
    if len(shapes) > SHAPES_MAX:
        errors.append(f"shapes 最多 {SHAPES_MAX} 个")
    for shape in shapes:
        t = str(shape.get("template") or "")
        if not shape.get("name") or "{w}" not in t:
            errors.append(f"形态 {shape.get('name')} 缺 name 或模板里没有 {{w}}")
        elif t.count("(") != t.count(")"):
            errors.append(f"形态 {shape['name']} 括号不配平")
        for fam in shape.get("families") or []:
            if fam not in fams:
                errors.append(f"形态 {shape['name']} 引用了不存在的族 {fam}")
    for item in brief.get("exclude") or []:
        if not isinstance(item, dict) or not item.get("field"):
            errors.append("exclude 每项需要 {field, reason}")
    return errors


def validate_case_settings(d, parent=None):
    """Validate optional per-case injection overrides without changing plan scope."""
    if 'case_settings' not in d:
        return None
    overrides = d['case_settings']
    if (not isinstance(overrides, list) or not isinstance(d.get('exprs'), list)
            or len(overrides) != len(d['exprs']) or not all(isinstance(s, dict) for s in overrides)):
        return 'case_settings 必须是与 exprs 对齐的设置对象列表'
    global_settings = d.get('settings', {})
    if not isinstance(global_settings, dict):
        return 'inject.settings 必须是设置对象'
    scope = {'region': 'USA', 'delay': 1, 'instrumentType': 'EQUITY'}
    scope.update({k: v for k, v in (parent if parent is not None else global_settings).items() if k in scope})
    if scope['region'] not in ('USA','HKG') or scope['instrumentType']!='EQUITY' or type(scope['delay']) is not int or scope['delay'] != 1:
        return 'case_settings 仅支持现有 USA或HKG/EQUITY/D1 计划'
    for override in [global_settings, *overrides]:
        for key in scope:
            if key in override and (type(override[key]) is not type(scope[key]) or override[key] != scope[key]):
                return 'case_settings 不允许改变 ' + key
        try:
            json.dumps(override, allow_nan=False)
        except (TypeError, ValueError):
            return 'case_settings 必须是有限 JSON 设置'
    return None


def validate_directive(d):
    if not isinstance(d, dict) or d.get("op") not in DIRECTIVE_OPS:
        return f"未知 op：{(d or {}).get('op') if isinstance(d, dict) else d}"
    missing = [k for k in DIRECTIVE_OPS[d["op"]] if d.get(k) in (None, "", [])]
    if missing:
        return f"{d['op']} 缺少 {missing}"
    if d["op"] == "inject" and (not isinstance(d["exprs"], list) or len(d["exprs"]) > 6):
        return "inject.exprs 必须是 1~6 条表达式"
    if d['op'] == 'inject':
        error = validate_case_settings(d)
        if error:
            return error
    if d["op"] == "add_fields":
        rows = d["fields"]
        if not isinstance(rows, list) or not 1 <= len(rows) <= ADD_FIELDS_MAX:
            return f"add_fields.fields 必须是 1~{ADD_FIELDS_MAX} 个字段"
        if not all(isinstance(r, dict) and r.get("dataset") and r.get("field") for r in rows):
            return "add_fields.fields 每项都要有 dataset 和 field"
    if d["op"] == "slots" and not (isinstance(d["value"], int) and 1 <= d["value"] <= 8):
        return "slots.value 必须是 1~8 的整数"
    if d["op"] == "lever_result" and (num(d["pc_before"]) is None or num(d["pc_after"]) is None):
        return "lever_result 的 pc_before/pc_after 必须是数字"
    return None


def stem(field):
    """字段词干：数字统一成 #，去掉尾部编号。同词干 = 同族（label_3bucket_20day 与 label_4bucket_60day 同族）。"""
    return re.sub(r"(_#)+$", "", re.sub(r"\d+", "#", field))


# ── 基础工具 ─────────────────────────────────────────────────────────
def num(value):
    """有限浮点数，否则 None。"""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def valid(row):
    return (row.get("status") in VALID and row.get("alpha")
            and num(row.get("sharpe")) is not None and num(row.get("fitness")) is not None)


def artifact(row):
    """只确认具体候选异常；高指标本身仅进入核验。"""
    from tools.anomaly_audit import classify
    result = classify(row)
    return result['reason'] if result['state'] == 'ANOMALY' else None


def _flip_row(row):
    """把一行结果取反（等价于在表达式外面套 reverse()）。

    负 Sharpe 的信号不是「没信号」，是「方向反了」：sharpe / fitness / margin_bp 一起变号，
    long 与 short 互换，分年 Sharpe 一起取反。只有这样才能让 _after_confirm 把它当成
    1.85 / 2.76 / 107bp 的正向候选继续往下调（2026-11-28）。
    """
    out = dict(row)
    expr = row.get("expr")
    if expr:
        out["expr"] = f"reverse({expr})"
    for k in ("sharpe", "fitness", "margin_bp"):
        v = num(row.get(k))
        if v is not None:
            out[k] = -v
    if row.get("long") is not None and row.get("short") is not None:
        out["long"], out["short"] = row["short"], row["long"]
    yearly = row.get("yearly")
    if isinstance(yearly, dict):
        out["yearly"] = {k: (-v if isinstance(v, (int, float)) else v) for k, v in yearly.items()}
    elif isinstance(yearly, list):
        out["yearly"] = [(-v if isinstance(v, (int, float)) else v) for v in yearly]
    out["sign"] = -1
    # 🔴 2026-11-28 修（Codex 审查 #1）：取反只改了 expr 和指标，alpha 仍是**原式**的 ID。
    # 原式的 PnL 与 reverse() 正好相反 ⇒ 拿这个 ID 去查 PC/SC 会查到反过来的那条，
    # 拿它当 base 去提交则会交成原式（Sharpe 是负的）。所以必须打标记：
    #   flipped=True      → 这不是一条真实存在的 alpha，只是「反向后大概长这样」的预测
    #   origin_alpha      → 原式 ID，只作溯源，禁止用来查相关性、禁止进候选池、禁止提交
    # 注意：alpha 字段保留原式 ID（否则 valid() 会把这一行判成无效，取反就白做了），
    # 但任何「查相关性 / 进候选池 / 报可交」的地方都必须先看 flipped 标记把它挡掉。
    out["flipped"] = True
    out["origin_alpha"] = row.get("alpha")
    return out


def anomaly(row):
    """返回该行不可用的原因（伪影或持仓过少），正常返回 None。"""
    from tools.anomaly_audit import classify
    audit = classify(row)
    why = audit['reason'] if audit['state'] != 'CLEAR' else None
    if why or not valid(row):
        return why
    long_, short = row.get("long"), row.get("short")
    if long_ is not None and short is not None and long_ + short < MIN_POSITIONS:
        return f"持仓 {long_}+{short} < {MIN_POSITIONS}"
    return None


def thick(row):
    """厚 margin 慢信号：Sharpe 上不去，但 margin 厚、换手低 —— PC 最低的那一象限。

    看绝对值：负 Sharpe + 负 margin 的行等价于 reverse() 之后的正向厚信号，
    所以这里不区分方向，方向由 _after_first 的 sign 决定（见 THICK_SEED 注释）。
    """
    line = prof("thick_seed", THICK_SEED)
    sh, mg, tvr = num(row.get("sharpe")), num(row.get("margin_bp")), num(row.get("turnover"))
    if sh is None or mg is None or tvr is None:
        return False
    return abs(sh) >= line[0] and abs(mg) >= line[1] and tvr <= line[2]


def usable(row, minimum=None):
    minimum = minimum or prof("usable", USABLE_FULL)
    return (valid(row) and not anomaly(row)
            and num(row["sharpe"]) >= minimum[0] and num(row["fitness"]) >= minimum[1])


def final_min(region=None):
    """进终审的本地门槛，按地区分。

    USA 是大池（TOP3000），Sharpe/Fitness 线才站得住；小池（HKG/IND/DEU/GBR/KOR…）
    平台自己就把 LOW_SHARPE/LOW_FITNESS 降级成 WARNING，本地再用 USA 线卡就是自伤。
    依据见 FINAL_MIN_SMALL 上方的实证。
    """
    if (region or "USA").upper() == "USA":
        return prof("final_min", FINAL_MIN)
    return prof("final_min_small", FINAL_MIN_SMALL)


def final_eligible(row, region=None):
    tvr = num(row.get("turnover"))
    # 进终审用地区门槛（USA=FINAL_MIN，其他=FINAL_MIN_SMALL），不用 1.58 —— 见 FINAL_MIN 注释。
    return (usable(row, final_min(region)) and tvr is not None and tvr <= TVR_MAX
            and pp_ok(row.get("expr") or ""))


def tvr_distance(tvr, band=TVR_BAND):
    tvr = num(tvr)
    if tvr is None:
        return float("inf")
    return max(band[0] - tvr, tvr - band[1], 0.0)


def score(row, band=TVR_BAND, theme_weight=0.5):
    """候选排序：fitness 为主，Sharpe 次之，margin 加分，出带扣分，超 70% 重罚。

    ASI Power Pool 额外约束（官方 Workshop 03 第 05 节）：Robust Universe 门槛是
    **自身 Sharpe 的 90%**，追高 Sharpe（>2.5）会被这个动态上限反杀。
    所以 PP 模式下超过 `prof("sharpe_sweet")` 上限后不再加分、反而按超出量扣分，
    把排序推向「稳在 1.4~2.3 且 breadth 干净」，而不是「越猛越好」。
    """
    sh, fit = abs(num(row.get("sharpe")) or 0), abs(num(row.get("fitness")) or 0)
    s = fit + 0.25 * sh
    sweet = prof("sharpe_sweet")
    if sweet and sh > sweet[1]:
        s -= 1.5 * (sh - sweet[1])
    tvr = num(row.get("turnover"))
    if tvr is None:
        s -= 0.5
    elif tvr > TVR_MAX:
        s -= 3.0
    else:
        s -= theme_weight * 4 * tvr_distance(tvr, band)
    margin = num(row.get("margin_bp"))
    if margin is not None:
        s += max(min(margin, 100.0), 0.0) / 200.0
    return s


def decay_step(decay, turnover):
    """官方 PPT 第 11 页的 turnover → decay 阶梯。"""
    for threshold, multiplier, offset in ((0.7, 4, 0), (0.6, 3, 3), (0.5, 3, 0),
                                          (0.4, 2, 0), (0.35, 1, 4), (0.30, 1, 2)):
        if turnover > threshold:
            return int(decay * multiplier + offset)
    return int(decay)


def signed(expr, sign):
    return expr if sign >= 0 else f"-({expr})"


def _wraps_whole(text):
    """text 以 '(' 开头时，判断这对括号是否包住整个字符串。"""
    depth = 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i == len(text) - 1
    return False


def parse_outer(expr):
    """拆出最外层时序算子：返回 (negated, op, arg, window)；不是 ts_x(arg,N) 时 op=None。"""
    e = expr.strip()
    negated = False
    if e.startswith("-(") and _wraps_whole(e[1:]):
        negated, e = True, e[2:-1].strip()
    elif e.startswith("-"):
        negated, e = True, e[1:].strip()
    m = re.match(r"^(ts_[a-z_]+)\((.*)\)$", e, re.S)
    if not m or not _wraps_whole(e[len(m.group(1)):]):
        return negated, None, e, None
    inner = m.group(2)
    depth, cut = 0, -1
    for i, ch in enumerate(inner):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            cut = i
    if cut < 0:
        return negated, None, e, None
    arg, window = inner[:cut].strip(), inner[cut + 1:].strip()
    if not window.isdigit():
        return negated, None, e, None
    return negated, m.group(1), arg, int(window)


def wrapped_field(field, ftype):
    base = f"vec_avg({field})" if ftype == "VECTOR" else field
    return f"winsorize(ts_backfill({base},120),std=4)"


# ── 双字段 L0 构造（2026-11-26 按用户要求加，必须【同数据集】）──────────────
# 为什么加：实测当前 48/48 条候选全是「normalize(单字段 ts 算子)」这一个宏观骨架，
#   而打工人检查表 §3 明确：这是平台最拥挤的骨架，一批里最多只该占 1/4。
#   同一骨架堆几万条，只会在「PC 调不动的维度」（算子/分组/门控/decay，实测 ±0.002~0.02）上打转。
# 为什么必须同数据集：
#   ① ATOM 通道要求单一数据集（U7：单数据集 = ATOM，独立配额，最好交的形态）；
#   ② U3 偏好单库、1~2 条腿；混库只在实在交不出时才用。
#   同库双字段仍是 ATOM（mask 证明：dataset.id 相同）。
#
# 实测家底：USA 库里同数据集反义配对 1577 个（已过 MATRIX + cov>=0.85 + 非支撑字段），
#   分布在 66 个数据集，最大几个：analyst_revision_horizons 160 / model10 142 /
#   intraday_pv_feats 129 / option_horizon_decomp 113 / option_chart_model 86。
# 三种构造（对应打工人 zero-order-field-factory §4 Step 2）：
#   spread    subtract(A,B)                         净方向：多空/买卖/涨跌的差
#   surprise  divide(subtract(A,B), add(abs(B),1))  预期差：相对基准的偏离（分母 +1 防 0）
#   dispersion abs(subtract(rank(A),rank(B)))       分歧度：两侧意见差多少
OPPOSED_PAIRS = (
    ("bull", "bear"), ("buy", "sell"), ("call", "put"), ("positive", "negative"),
    ("actual", "estimate"), ("high", "low"), ("bid", "ask"), ("gross", "net"),
    ("inflow", "outflow"), ("upgrade", "downgrade"), ("increase", "decrease"),
    ("long", "short"), ("up", "down"), ("asset", "liability"), ("gain", "loss"),
    ("highest", "lowest"), ("highest", "lowest"), ("max", "min"), ("begin", "end"),
    ("start", "end"), ("first", "last"), ("upper", "lower"), ("top", "bottom"),
    ("best", "worst"), ("strong", "weak"), ("over", "under"), ("above", "below"),
    ("open", "close"), ("entry", "exit"), ("import", "export"), ("supply", "demand"),
)
PAIR_SHAPES = ("spread", "surprise", "dispersion")
PAIR_MIN_COV = 0.85          # 配对字段的最小覆盖率（低于这个数持仓会稀，出不了有效 alpha）


def pair_peer(field, pool):
    """在【同一数据集】的字段池里找 field 的反义配对字段；找不到返回 None。

    只做名字层面的反义检测（bull/bear 之类），不做语义推理 —— 宁可漏，不可错。
    配对必须同类型（都 MATRIX）且覆盖率达标，否则表达式合法但结果稀疏。
    """
    low = (field or "").lower()
    names = {(f.get("field") or "").lower(): f for f in (pool or [])
             if (f.get("field") or "").lower() != low}
    for a, b in OPPOSED_PAIRS:
        for x, y in ((a, b), (b, a)):
            if x not in low:
                continue
            cand = low.replace(x, y)
            if cand not in names:
                continue
            peer = names[cand]
            if (peer.get("type") or "MATRIX") != "MATRIX":
                continue
            cov = peer.get("cov")
            if cov is not None and cov < PAIR_MIN_COV:
                continue
            return peer
    return None


def pair_cases(me, peer, ftype="MATRIX"):
    """同数据集双字段的三种 L0 构造。返回 [(expr, mechanism), ...]。

    外层不套任何 normalize —— 这就是「不同骨架」的意义所在。
    窗口/分组交给后续 SHAPE / GROUP 阶段（与单字段走同一条流水线）。
    """
    a = wrapped_field(me, ftype)
    b = wrapped_field(peer, "MATRIX")
    return [
        (f"subtract({a},{b})", "pair_spread"),
        (f"divide(subtract({a},{b}),add(abs({b}),1))", "pair_surprise"),
        (f"abs(subtract(rank({a}),rank({b})))", "pair_dispersion"),
    ]


def select_arms(arms, keys, k, c=0.25):
    """UCB：历史成功率（Beta(1,1) 平滑）+ 探索项。确定性排序，便于复现。"""
    total = sum((arms.get(key) or [0, 0])[0] for key in keys) + 1
    order = {key: i for i, key in enumerate(keys)}

    def ucb(key):
        n, s = (arms.get(key) or [0, 0])[:2]
        return (s + 1) / (n + 2) + c * math.sqrt(math.log(total + 1) / (n + 1))

    return sorted(keys, key=lambda key: (-ucb(key), order[key]))[:k]


def arm_expr(arm, base_expr):
    kind, *rest = arm.split("|")
    if kind == "group":
        op, grouping = rest
        basic = BASIC_GROUPS | set(prof("groups", ()))
        argument = grouping if grouping in basic else f"densify({grouping})"
        return f"{op}({base_expr},{argument})"
    gate = rest[0]
    exit_ = GATE_EXITS.get(rest[1] if len(rest) > 1 else "", "-1")
    return f"trade_when({gate},{base_expr},{exit_})"


def _case(expr, settings, mechanism, stage, *, parent=None, control=False, arm=None):
    return {"expr": expr, "settings": dict(settings), "mechanism": mechanism, "stage": stage,
            "parent_alpha": parent, "control": control, "arm": arm}


def _remember(family, row, passed_mode=None):
    """FULL 行进入家族的全部候选池（终审从这里挑）。"""
    # 取反行（flipped）不是真实 alpha：它的 ID 指向原式，进了候选池就会拿错 PnL 去终审/提交。
    if row.get("flipped"):
        return
    # 🔴 2026-11-28：mode 缺失时按「未知」处理 —— 不当成 FULL 的正面证据。
    # 但「未知」也不能一律拒收：杠杆/加腿阶段的 row 是 case 级设置，本身不带 simulationMode，
    # 而它们恰恰是最该进终审池的（sibling 把 PC 降下来的那种）。
    # 所以顺序是：row.settings → family.passed_mode（调用方给的旁证）→ 都没有才不收。
    mode = str((row.get("settings") or {}).get("simulationMode") or "").upper()
    if not mode:
        mode = str(passed_mode or "").upper()
    if valid(row) and mode == "FULL":
        pool = family.setdefault("full_rows", [])
        if all(r.get("alpha") != row["alpha"] for r in pool):
            pool.append({k: row.get(k) for k in (
                "expr", "settings", "mechanism", "stage", "status", "alpha", "sharpe", "fitness",
                "turnover", "margin_bp", "long", "short", "arm", "sibling")})


def _set_base(family, row):
    family["base"] = {k: row.get(k) for k in (
        "expr", "settings", "status", "alpha", "sharpe", "fitness", "turnover", "margin_bp",
        "long", "short", "mechanism", "sibling")}


def _close(family, verdict, reason, **extra):
    return {"verdict": verdict, "reason": reason, **extra}


# ── 阶段 ──────────────────────────────────────────────────────────────
# PC 在确认阶段只是「读数」：决定先上哪些杠杆，不淘汰任何字段。
# PC 只在终审当硬门；终审只差相关性（PC/SC）时自动进入一次「加腿」。
SLOT_STAGES = ("FIRST", "CONFIRM", "SHAPE", "GROUP", "GATE", "LEG")
STAGE_PRIORITY = {"LEG": 0, "GATE": 1, "GROUP": 2, "SHAPE": 3, "CONFIRM": 4, "FIRST": 5}
CORR_CHECKS = {"PROD_CORRELATION", "SELF_CORRELATION"}
# 🔴 2026-11-28（P3 连带修）：能进「可交」档的未决项。
# YEARLY 是**本地**按年 PnL 算的尾段保护，平台 checks 里没有这一项；
# 小池（HKG/IND 等）历史短，常常凑不满 TAIL_YEARS 两年，于是 YEARLY 永远 pending，
# 把「平台其实收」的候选永久堵在 PC_UNKNOWN。
# 尾段崩了平台也会收（它不看这个），所以 YEARLY 只该打标提醒，不该否决提交资格。
LATE_CHECKS = CORR_CHECKS | {"YEARLY"}


def decide(family, rows, ctx):
    """一个占槽阶段全部结束后调用。rows = 该阶段每个作业的 case+result 合并行。"""
    stage = family["stage"]
    # 走到 FIRST 之后的任何阶段，都已经在 FULL 下跑（P7：QUICK 只用于一阶方向）
    passed_mode = "FULL" if stage in ("CONFIRM", "SHAPE", "GROUP", "GATE", "LEG") else None
    from tools.anomaly_audit import classify
    isolated = [(row, classify(row)) for row in rows if valid(row) and classify(row)['state'] != 'CLEAR']
    if isolated:
        family.setdefault('isolated_candidates', {}).update({r['alpha']:a for r,a in isolated})
    rows = [r for r in rows if not any(r is bad for bad, _ in isolated)]
    if not any(valid(r) for r in rows) and isolated:
        confirmed = all(a['state'] == 'ANOMALY' for _, a in isolated)
        return _close(family, 'ANOMALY' if confirmed else 'ANOMALY_REVIEW',
                      '；'.join(r['alpha'] + ' ' + a['reason'] for r,a in isolated))
    for row in rows:
        _remember(family, row, passed_mode=passed_mode)
    handler = {"FIRST": _after_first, "CONFIRM": _after_confirm, "SHAPE": _after_shape,
               "GROUP": _after_branch, "GATE": _after_branch, "LEG": _after_leg}[stage]
    return handler(family, rows, ctx)


def _recent(yearly):
    """把逐年 Sharpe 折成近两年统计量：返回 (均值, 最低, 最高)；不足两年返回 None。

    yearly 形如 [[2014, 4.69], [2015, 3.38], ...]，由 smart_machine 的 yearly 检查灌进 row。
    这里只用「最后两个自然年」，与平台 LOW_2Y_SHARPE 的口径一致（回测到 2023-12-31 ⇒ 2022/2023）。
    """
    pts = {}
    for item in yearly or []:
        try:
            year, sharpe = item[0], num(item[1])
        except (TypeError, IndexError):
            continue
        if sharpe is None:
            continue
        try:
            pts[int(year)] = sharpe
        except (TypeError, ValueError):
            continue
    if len(pts) < 2:
        return None
    last = [pts[y] for y in sorted(pts)[-2:]]
    return sum(last) / 2.0, min(last), max(last)


def _rescue_budget(ctx, family):
    """近两年救援的日配额。ctx 是 smart_machine 的共享字典，改这里等于改它的计数。

    默认不限量（RECENT_CAP=None），只计数；传了 recent_cap / recent_per_dataset 才限。
    计数只活在进程内存里，所以必须按自然日重置：否则跑满上限之后当天再也救不了，
    重启后又从 0 开始，等于配额失效。
    """
    if ctx is None:
        return False
    today = time.strftime("%Y-%m-%d")
    if ctx.get("recent_rescue_day") != today:
        ctx["recent_rescue_day"] = today
        ctx["recent_rescues"] = 0
        ctx["recent_rescue_by_dataset"] = {}
    used = ctx.get("recent_rescues") or 0
    cap = ctx.get("recent_cap", RECENT_CAP)
    if cap is not None and used >= cap:
        return False
    per = ctx.setdefault("recent_rescue_by_dataset", {})
    dataset = family.get("dataset") or "?"
    per_cap = ctx.get("recent_per_dataset", RECENT_PER_DATASET)
    if per_cap is not None and (per.get(dataset) or 0) >= per_cap:
        return False
    per[dataset] = (per.get(dataset) or 0) + 1
    ctx["recent_rescues"] = used + 1
    return True


def strong_seed(row, sign):
    sh, fit = num(row.get("sharpe")), num(row.get("fitness"))
    line = prof("strong", STRONG_QUICK)
    return sh is not None and fit is not None and sign * sh >= line[0] and sign * fit >= line[1]


def keep_going(row, family):
    """调优阶段能不能当基线：正常用 USABLE_FULL；强种子家族放宽到「有效、非伪影、方向没反」。"""
    if usable(row):
        return True
    if family.get("thick_seed") and valid(row) and not anomaly(row) and thick(row) \
            and num(row["sharpe"]) > 0:
        return True
    return bool(family.get("strong_seed")) and valid(row) and not anomaly(row) and num(row["sharpe"]) > 0


def _after_first(family, rows, ctx):
    seed_line = prof("seed", SEED_QUICK)
    seeds = []
    rescued = []
    for row in rows:
        if not valid(row) or anomaly(row):
            continue
        sh, fit = num(row["sharpe"]), num(row["fitness"])
        if sh >= seed_line[0] and fit >= seed_line[1]:
            seeds.append((row, 1))
            continue
        elif sh <= -seed_line[0] and fit <= -seed_line[1]:
            seeds.append((row, -1))
            continue
        # 厚 margin 通道（2026-11-28）：Sharpe 0.9~1.2 但 margin 厚、换手低 —— 不判 NO_SEED。
        if thick(row):
            family["thick_seed"] = True
            seeds.append((row, 1 if sh > 0 else -1))
            continue
        # 原门槛没过，但近两年可能还活着 —— 方向按「近两年」定，不按全期定。
        rec = _recent(row.get("yearly"))
        if rec is None:
            continue
        mean2, low2, high2 = rec
        lo, floor = RECENT_SEED[0], RECENT_SEED[1]
        if mean2 >= lo and high2 >= lo and abs(sh) >= floor:
            rescued.append((row, 1, mean2))
        elif mean2 <= -lo and low2 <= -lo and abs(sh) >= floor:
            rescued.append((row, -1, mean2))
    if not seeds and rescued:
        rescued.sort(key=lambda item: item[2], reverse=True)
        row, sign, mean2 = rescued[0]
        if _rescue_budget(ctx, family):
            family["rescue"] = f"近两年均值 {mean2:.2f}（全期 {num(row['sharpe']):.2f}）"
            seeds = [(row, sign)]
    if not seeds:
        best = max((abs(num(r["sharpe"])) for r in rows if valid(r)), default=None)
        gaps = sum(1 for r in rows if not valid(r))
        if gaps:   # AGENTS.md §3：无法核对的回执标待补，不下负面结论
            shown = f"，已测最好 |Sharpe| {best:.2f}" if best is not None else ""
            return _close(family, "INCOMPLETE",
                          f"一阶 {gaps}/{len(rows)} 条无有效回执（待补）{shown}",
                          missing=[r.get("job") for r in rows if not valid(r)])
        return _close(family, "NO_SEED", f"一阶最好 |Sharpe| {best:.2f}" if best is not None
                      else "一阶无有效结果")
    band, weight = ctx.get("band", TVR_BAND), ctx.get("theme_weight", 0.5)
    # 一阶已是 FULL（2026-11-26 起 BASE 就是 FULL）：CONFIRM 阶段会投「同样的表达式 + 同样的设置」，
    # job_key 与一阶完全相同，会被自己的 by_key 判重挡住 —— 家族永远等不到新回执，最后卡成
    # NEAR/INCOMPLETE。所以这里直接把一阶这 5 条 FULL 结果当终审，走 _after_confirm 的判定。
    if ctx.get("first_is_full"):
        family["full_rows"] = list(rows)
        # 🔴 2026-11-28 修：这条分支原来把【带符号的原始行】直接丢给 _after_confirm，
        # 把上面刚识别出来的 sign=-1 全扔了。后果是反向信号（sharpe 很负、fitness 很负、
        # margin 很负 = reverse() 之后是又强又厚的信号）一律被 usable() 判死，
        # 家族落成 QUICK_ARTIFACT「FULL 确认最好 Sharpe <正的兄弟行>」。
        # 实证：wave_sm_usa_d1_sweet 9924 条一阶里有 41 条 |Sharpe|>=1.2 且 |Fitness|>=0.6 的
        # 强反向信号，38 条被判 QUICK_ARTIFACT 丢弃，其中 5 条 reverse 后直接过 1.58/1.0
        # （risk60 rsk60_last / rsk60_offer 反向后 Sh 1.85、Fit 2.76、换手 5.2%、margin 107bp）。
        # 这条分支是 2026-11-26 改「一阶就上 FULL」时新加的，等于把原来的 CONFIRM 取反逻辑绕掉了。
        signs = {r.get("job"): s for r, s in seeds if r.get("job")}
        flipped = [_flip_row(r) if signs.get(r.get("job"), 1) < 0 else r for r in rows]
        # 取反行只是「反向后大概长这样」的假设，alpha ID 还是原式的（见 _flip_row 注释），
        # 所以绝不能进候选池 full_rows —— 否则终审/提交会拿原式（负 Sharpe）去交。
        family["full_rows"] = [r for r in flipped if not r.get("flipped")]
        family["flip_rows"] = [r for r in flipped if r.get("flipped")]
        family["flipped"] = len(family["flip_rows"])
        return _after_confirm(family, flipped, ctx)
    seeds.sort(key=lambda item: score(item[0], band, weight), reverse=True)
    picked, mechanisms = [], set()
    strong = [(row, sign) for row, sign in seeds if strong_seed(row, sign)]
    for row, sign in strong:                     # 强种子全部送 FULL（一阶最多 5 条）
        if signed(row["expr"], sign) not in {signed(r["expr"], s) for r, s in picked}:
            picked.append((row, sign))
            mechanisms.add(row.get("mechanism"))
    for row, sign in seeds:
        if len(picked) >= 2:
            break
        if row.get("mechanism") in mechanisms:
            continue
        mechanisms.add(row.get("mechanism"))
        picked.append((row, sign))
    if strong:
        family["strong_seed"] = True
    top, sign = picked[0]
    family.update(seed_core=top["expr"], seed_sign=sign, seed_alpha=top["alpha"])
    # ── 2026-11-26：把「一阶赢的是截面还是时序」接进决策链 ────────────────
    # 老师/官方的三阶逻辑：一阶看信号落在截面上还是时间上，二阶按那个方向继续放大。
    # 之前 stage1 会打 signal_axis 标签，但只有 coverage.py 拿它出报表，_after_first 从不读
    # ⇒ 二阶无论哪种信号都机械地套 group_*，时序信号被迫「先分组」，白烧一批。
    # 现在：记录胜出轴，shape_cases() 据此决定「先扫窗口」还是「直接上分组」。
    axis_weight = {}
    for row, _ in picked:
        ax = row.get("signal_axis")
        if ax:
            axis_weight[ax] = axis_weight.get(ax, 0) + 1
    family["signal_axis"] = (max(axis_weight, key=axis_weight.get) if axis_weight else None)
    # 宏观骨架：双字段构造 vs 单字段 normalize 包装。打工人检查表 §3 要求后者一批 ≤1/4。
    family["macro_skeleton"] = ("two_field" if str(top.get("mechanism") or "").startswith("pair_")
                                else "single_field")
    family["seed_map"] = {signed(row["expr"], s): [row["expr"], s] for row, s in picked}
    full = {"simulationMode": "FULL"}
    cases = [_case(signed(row["expr"], s), full, "full_confirm", "CONFIRM", parent=row["alpha"],
                   control=i == 0) for i, (row, s) in enumerate(picked)]
    tvr = num(top.get("turnover"))
    if tvr is not None and tvr > band[1]:
        decay = ctx.get("base_decay", 4)
        cases.append(_case(signed(top["expr"], sign),
                           {**full, "decay": decay_step(decay, tvr)},
                           "confirm_decay", "CONFIRM", parent=top["alpha"]))
    return {"next": "CONFIRM", "cases": cases}


def _after_confirm(family, rows, ctx):
    good = [r for r in rows if usable(r)]
    if not good and family.get("thick_seed"):    # 厚 margin 种子：Fitness 不够也继续，不判 QUICK 假象
        good = [r for r in rows if valid(r) and not anomaly(r) and thick(r)
                and num(r.get("sharpe")) > 0]
    if not good and family.get("strong_seed"):   # 强种子：FULL 弱一些也继续调，不判假象
        good = [r for r in rows if keep_going(r, family)]
        if good:
            family["weak_full"] = True
    if not good:
        best = max((num(r["sharpe"]) for r in rows if valid(r)), default=None)
        if best is None:              # FULL 一条都没收回：技术待补，不是 QUICK 假象
            return _close(family, "INCOMPLETE", "FULL 确认没有收回有效结果（待补）",
                          missing=[r.get("job") for r in rows if not valid(r)])
        return _close(family, "QUICK_ARTIFACT", f"FULL 确认最好 Sharpe {best:.2f}")
    band, weight = ctx.get("band", TVR_BAND), ctx.get("theme_weight", 0.5)
    good = sorted(good, key=lambda r: score(r, band, weight), reverse=True)[:2]
    # 🔴 2026-11-28 修（Codex 审查 #1）：取反行（flipped）的 alpha 是原式的 ID，
    # 拿它去查 PC/SC 会查到反过来的那条 PnL，拿它当 base 会交成负 Sharpe 的原式。
    # 所以：有真实 alpha 就优先用真实的；全是取反行时，先按 reverse(expr) 重跑一条 FULL，
    # 等它自己的 alpha 回来再进 PC_WAIT。
    real = [r for r in good if not r.get("flipped")]
    if not real:
        full = {"simulationMode": "FULL"}
        cases = [_case(r["expr"], r.get("settings") or full, "flip_resim", "CONFIRM",
                       parent=None, control=i == 0)
                 for i, r in enumerate(good)]
        family["flip_resim"] = True
        return {"next": "CONFIRM", "cases": cases}
    good = real
    family["pc_rows"] = {r["alpha"]: r for r in good}
    # 基础指标修复优先；相关性只在终审前检查。
    return after_pc(family, {}, ctx)


def after_pc(family, pcs, ctx):
    """PC 读数齐了（None = 超时未算出）。只记录、只用来选杠杆，不淘汰。"""
    if family.get("pc_phase") == "shape":
        return _after_shape_pc(family, pcs, ctx)
    done = [a for a, c in (family.get("pp_checks") or {}).items() if c and "ALREADY_SUBMITTED" in c]
    if done:                         # 用户已经交了这个族的某条：再调只会撞 SC / Power Pool 相关性
        family["pc_phase"] = None
        return _close(family, "SUBMITTED", f"用户已提交 {'、'.join(done)}，本族不再调")
    if family.get("pc_phase") == "pp_shape":
        return _after_pp_shape(family, ctx)
    rows = family.get("pc_rows") or {}
    family.setdefault("pc", {}).update({a: pcs.get(a) for a in rows})
    band, weight = ctx.get("band", TVR_BAND), ctx.get("theme_weight", 0.5)

    def rank_key(row):
        pc = num(pcs.get(row["alpha"]))
        return (pc is not None and pc <= PC_OK, score(row, band, weight))

    best = max(rows.values(), key=rank_key)
    _set_base(family, best)
    pc = num(pcs.get(best["alpha"]))
    family["pc_first"] = family["pc_value"] = pc
    cases = shape_cases(family, ctx)
    if prof("pc_gate", True) and pc is not None and pc > PC_OK and lever_allowed("sibling", family, ctx):
        cases = _dedupe(cases + sibling_cases(family, ctx), family["base"])
    if prof("early_check"):
        diag = pp_diagnose((family.get("pp_checks") or {}).get(best["alpha"]))
        family["pp_diag"] = diag
        if diag and diag["fails"]:
            cases = _dedupe(cases + pp_repair_cases(family, diag), family["base"])
    return {"next": "SHAPE", "cases": cases, "dataset_pc": pc,
            "bank": {"field": family["field"], "type": family.get("type"), "expr": best["expr"],
                     "sharpe": num(best.get("sharpe")), "pc": pc}}


def sibling_cases(family, ctx):
    """杠杆①：同数据集、同语义族、占用更低的兄弟字段，只替换字段名（单变量）。"""
    base = family["base"]
    me = family["field"]
    brief = (ctx.get("brief_for") or (lambda d: None))(family["dataset"])
    pool = (ctx.get("dataset_fields") or (lambda d: []))(family["dataset"])
    mine = family_of(me, brief)
    sibs = [f for f in pool if f["field"] != me and family_of(f["field"], brief) == mine
            and f.get("type", "MATRIX") == family.get("type", "MATRIX")]
    sibs.sort(key=lambda f: ((f.get("alphas") or 0), (f.get("users") or 0), f["field"]))
    cases = []
    for sib in sibs[:SIBLINGS_MAX]:
        expr = re.sub(rf"\b{re.escape(me)}\b", sib["field"], base["expr"])
        if expr != base["expr"]:
            cases.append({**_case(expr, base["settings"], f"pc_lever_sibling", "SHAPE",
                                  parent=base["alpha"]), "extra_fields": [sib["field"]],
                          "sibling": sib["field"]})
    return cases


def _is_lever(row):
    return str(row.get("mechanism") or "").startswith(PC_LEVER_PREFIXES)


def _after_shape_pc(family, pcs, ctx):
    """杠杆变体的 PC 读齐：PC 过线者优先当基线，并把每个杠杆的实测效果交给调度层落盘。"""
    family["pc_phase"] = None
    rows = family.get("pc_rows") or {}
    family.setdefault("pc", {}).update({a: pcs.get(a) for a in rows})
    before = family.get("pc_first")
    effects = [{"lever": r.get("sibling") and "sibling" or r.get("mechanism"), "mechanism": r.get("mechanism"),
                "field": family["field"], "dataset": family["dataset"], "pc_before": before,
                "pc_after": num(pcs.get(a)), "sharpe": num(r.get("sharpe")),
                "fitness": num(r.get("fitness")), "alpha": a, "expr": r.get("expr")}
               for a, r in rows.items() if _is_lever(r)]
    band, weight = ctx.get("band", TVR_BAND), ctx.get("theme_weight", 0.5)
    candidates = {r["alpha"]: r for r in family.get("shape_rows", []) + [family["base"]]}
    candidates.update(rows)

    def rank_key(row):
        # 没读 PC 的非杠杆变体（decay/窗口）按基线 PC 算：decay 实测只动 ±0.01
        pc = num(pcs.get(row["alpha"])) if row["alpha"] in pcs else before
        pc = 1.0 if pc is None else pc
        return (pc <= PC_OK, -round(pc, 2), score(row, band, weight))

    best = max(candidates.values(), key=rank_key)
    _set_base(family, best)
    # 🔴 2026-11-28：选中的 base（尤其是 sibling 杠杆那条）必须进终审池，
    # 否则 final_request 只会从旧的一阶行里挑，杠杆等于白调。
    # pc_rows 的 row 是 case 级设置、不带 simulationMode，但这一轮确实跑在 FULL 下（
    # _after_confirm 已经确认过），所以用 explicit 旁证而不是无条件盖章。
    _remember(family, best, passed_mode="FULL")
    family["pc_value"] = num(pcs.get(best["alpha"])) if best["alpha"] in pcs else before
    if best.get("sibling"):
        family["active_field"] = best["sibling"]
    out = _group_stage(family, ctx)
    out["pc_effects"] = effects
    return out


UNIT_RANGE_OUTER = ("rank(", "group_rank(", "ts_rank(", "group_zscore(", "ts_zscore(", "zscore(",
                    "quantile(", "scale(", "normalize(", "winsorize(", "signed_power(")


def _unit_range(expr):
    """最外层输出是否落在 0~1 / 标准化区间。

    这类表达式套 hump 会冻死（L3：hump 限制每日变化量，0~1 的信号日变化远大于 0.005，
    第一刀就被截平，信号退化成常数 —— 2026-11-25 ra_tune_085 五条参数不同但指标完全相同就是这个）。
    所以 ts_target_tvr_hump 只对原始值域大的表达式试。
    """
    s = (expr or "").strip()
    while s.startswith("-") or s.startswith("("):
        s = s[1:].strip()
    return s.startswith(UNIT_RANGE_OUTER)


def shape_cases(family, ctx):
    """一次只改一个变量：decay、中性化、窗口邻档、换手精准控速。"""
    base = family["base"]
    settings = dict(base["settings"])
    decay = settings.get("decay", ctx.get("base_decay", 4))
    tvr = num(base.get("turnover"))
    lo, hi = ctx.get("band", TVR_BAND)
    if tvr is not None and tvr > hi:
        decays = [decay_step(decay, tvr), decay + 4]
    elif tvr is not None and tvr < lo:
        decays = [max(0, decay - 2), max(0, decay - 3)]
    else:
        decays = [decay + 2]
    cases = [_case(base["expr"], {**settings, "decay": d}, f"decay_{d}", "SHAPE",
                   parent=base["alpha"]) for d in dict.fromkeys(decays) if d != decay]
    # 2026-11-26 按课程加（用户要求）：换手越界时除调 decay，再试 ts_target_tvr_* 精准控速。
    # 算子语义已实测确认：`ts_target_tvr_decay(x, target_tvr=…)` 是「自动调 ts_decay 命中目标换手」，
    # 只能把换手往低压（decay 只会更平滑），所以主要用于换手高于区间上限；低于下限时也试一条探边界。
    # 课程口径：其他指标跟着变好才保留，变差说明原信号只是碰巧 —— 判定由 keep_going / score 自动做。
    if tvr is not None and (tvr > hi or tvr < lo):
        target = round((lo + hi) / 2, 2)                  # 15~30% 带的中值 0.22
        tag = f"tvr{int(target * 100)}"
        cases.append(_case(f"ts_target_tvr_decay({base['expr']}, target_tvr={target})",
                           {**settings, "decay": 1}, f"{tag}_decay", "SHAPE", parent=base["alpha"]))
        if not _unit_range(base["expr"]):                 # 0~1 输出套 hump 会冻死，跳过
            cases.append(_case(f"ts_target_tvr_hump({base['expr']}, target_tvr={target})",
                               {**settings, "decay": 1}, f"{tag}_hump", "SHAPE", parent=base["alpha"]))
    current = settings.get("neutralization", ctx.get("base_neutralization", "SUBINDUSTRY"))
    cases += [_case(base["expr"], {**settings, "neutralization": n}, f"neut_{n.lower()}", "SHAPE",
                    parent=base["alpha"]) for n in prof("neutralizations", NEUTRALIZATIONS)
              if n != current and lever_allowed(f"neut_{n.lower()}", family, ctx)]
    # ── 2026-11-26：按一阶胜出的轴决定「先放大哪一维」────────────────────
    # 官方/课程的三阶逻辑：一阶判断信号落在截面还是时间上，二阶沿那个方向放大。
    #   time_series 赢 ⇒ 时序算子对窗口最敏感，先扫窗口邻档（放在最前面，抢 FULL 槽）
    #   cross_section 赢 ⇒ 窗口意义小，把槽位让给中性化/decay
    # 这只是排序与取舍，不新增条目：两条路都不改变总条数，只是把额度花在正确的维度上。
    axis = family.get("signal_axis")
    window_cases = []
    seed = (family.get("seed_map") or {}).get(base["expr"])
    if seed:
        seed_core, seed_sign = seed
        negated, op, arg, window = parse_outer(seed_core)
        if op:
            prefix = "-" if negated else ""
            for nb in WINDOW_NEIGHBORS.get(window, (max(2, window // 2), window * 2)):
                window_cases.append(_case(signed(f"{prefix}{op}({arg},{nb})", seed_sign),
                                          settings, f"window_{nb}", "SHAPE", parent=base["alpha"]))
        elif axis != "cross_section":
            # 无外层 ts 算子（裸值/纯 rank）：只有确认是时序信号或未知时才补时序标准化
            w = wrapped_field(family["field"], family.get("type", "MATRIX"))
            for window in (22, 66):
                window_cases.append(_case(signed(f"ts_zscore({w},{window})", seed_sign), settings,
                                          f"ts_zscore_{window}", "SHAPE", parent=base["alpha"]))
    if axis == "time_series":
        cases = window_cases + cases          # 时序：窗口优先
    elif axis == "cross_section":
        cases = cases + window_cases          # 截面：窗口垫底，中性化 decay 优先
    else:
        cases = cases + window_cases          # 未知：保持原顺序
    return _dedupe(cases, base)


def _dedupe(cases, base):
    """去掉重复作业和与当前基线完全相同（表达式+设置）的作业。"""
    def key(expr, settings):
        return expr, tuple(sorted((settings or {}).items()))

    seen, out = {key(base["expr"], base.get("settings"))}, []
    for case in cases:
        k = key(case["expr"], case["settings"])
        if k in seen:
            continue
        seen.add(k)
        out.append(case)
    return out


def _best_of(family, rows, ctx):
    band, weight = ctx.get("band", TVR_BAND), ctx.get("theme_weight", 0.5)
    pool = [r for r in rows if keep_going(r, family)] + [family["base"]]
    return max(pool, key=lambda r: score(r, band, weight))


def _after_shape(family, rows, ctx):
    pc = family.get("pc_first")
    levers = [r for r in rows if _is_lever(r) and keep_going(r, family)]
    if prof("early_check") and (family.get("pp_diag") or {}).get("fails"):
        pool = [r for r in rows if keep_going(r, family)]
        fixes = [r for r in pool if str(r.get("mechanism") or "").startswith("pp_fix")]
        band, weight = ctx.get("band", TVR_BAND), ctx.get("theme_weight", 0.5)
        rest = sorted((r for r in pool if r not in fixes), key=lambda r: score(r, band, weight), reverse=True)
        pick = (fixes + rest[:1])[:PP_CHECK_MAX]
        if pick:                     # 修法变体逐条读提交检查，挑真正修好的当基线
            family["pp_rows"] = {r["alpha"]: r for r in pick}
            family["pc_phase"] = "pp_shape"
            family["shape_rows"] = pool
            return {"next": "PC_WAIT", "check_request": list(family["pp_rows"])}
    if prof("pc_gate", True) and pc is not None and pc > PC_OK and levers:
        band, weight = ctx.get("band", TVR_BAND), ctx.get("theme_weight", 0.5)
        levers.sort(key=lambda r: score(r, band, weight), reverse=True)
        family["pc_rows"] = {r["alpha"]: r for r in levers[:3]}
        family["pc_phase"] = "shape"
        family["shape_rows"] = [r for r in rows if keep_going(r, family)]
        return {"next": "PC_WAIT", "pc_request": list(family["pc_rows"])}
    best = _best_of(family, rows, ctx)
    _set_base(family, best)
    return _group_stage(family, ctx)


# ── ASI Power Pool：日本稳健性 / Robust Universe 对症修（官方 Workshop 03 第 05 节，2026-11-25）──────
# FULL 确认后先读 /alphas/{id}/check（免费、不占槽）。挂哪项只试哪项的修法，每种一条，单变量：
#   日本（LOW_ASI_JPN_SHARPE < 1.0）：winsorize 放宽到 std=5；外层分组换 market / industry
#       （本来没分组就套 group_rank(…,country)）；COUNTRY 中性化本来就在调参里。
#   Robust（保留 < 90%）：时序算子前先做一层 group_zscore(…,country)（模板 2）；truncation 降到 0.05。
# 变体跑完再逐条读提交检查，挂的项最少者当基线；日本修完仍 < 0.5 就停（这种多半是字段在日本没信号）。
PP_JPN_DEAD = 0.5
PP_CHECK_MAX = 5
_WRAPPED = re.compile(r"winsorize\(ts_backfill\((?:[^()]|\([^()]*\))*\),\s*std=\d+\)")


def pp_diagnose(checks):
    """提交检查 {名字: [结果, 值, 门槛]} → 日本 / Robust 两类的结论。没读到返回 None。"""
    if not checks or not any("JPN" in n or "ROBUST_UNIVERSE" in n for n in checks):
        return None                    # 没读到这两类（例如只回 ALREADY_SUBMITTED）：按「不知道」处理，不当成已通过
    out = {"fails": [], "jpn": None, "robust": {}, "names": []}
    for name, item in checks.items():
        result, value, limit = (list(item) + [None, None, None])[:3]
        if "JPN" in name:
            out["jpn"] = [result, num(value), num(limit)]
            if result == "FAIL":
                out["fails"].append("JPN")
                out["names"].append(name)
        elif "ROBUST_UNIVERSE" in name:
            out["robust"][name] = [result, num(value), num(limit)]
            if result == "FAIL" and "ROBUST" not in out["fails"]:
                out["fails"].append("ROBUST")
            if result == "FAIL":
                out["names"].append(name)
    return out


def outer_group(expr):
    """group_rank(X, G) / group_zscore(X, G) → (op, X, G)；外层不是分组返回 None。"""
    m = re.match(r"^(group_rank|group_zscore)\((.*)\)$", (expr or "").strip(), re.S)
    if not m:
        return None
    body, depth = m.group(2), 0
    for i in range(len(body) - 1, -1, -1):
        ch = body[i]
        if ch == ")":
            depth += 1
        elif ch == "(":
            depth -= 1
            if depth < 0:
                return None
        elif ch == "," and depth == 0:
            inner, group = body[:i].strip(), body[i + 1:].strip()
            return (m.group(1), inner, group) if inner and depth == 0 else None
    return None


def pp_repair_cases(family, diag):
    base = family["base"]
    expr, settings = base["expr"], dict(base["settings"])
    cases = []

    def add(e, st, mech):
        if e and e != expr or st != settings:
            cases.append(_case(e, st, mech, "SHAPE", parent=base["alpha"]))

    if "JPN" in diag["fails"]:
        if re.search(r"std=4\b", expr):
            add(re.sub(r"std=4\b", "std=5", expr), settings, "pp_fix_jpn_std5")
        og = outer_group(expr)
        if og:
            op, inner, group = og
            # Workshop 03 §05：日本动量弱、季节性强，market 分组在 JPN 常胜过 sector。
            # 顺序按官方给的优先级：market 优先，其次 industry，最后 country。
            for g in ("market", "industry", "country"):
                if g != group:
                    add(f"{op}({inner},{g})", settings, f"pp_fix_jpn_group_{g}")
        else:
            add(f"group_rank({expr},country)", settings, "pp_fix_jpn_group_country")
            add(f"group_rank({expr},market)", settings, "pp_fix_jpn_group_market")
        # Workshop 03 §05「Test SLOW or COUNTRY neutralization：SLOW 常比 SUBINDUSTRY 抬 JPN Sharpe」。
        # 我们 power_pool 基线已经是 SLOW，所以这里只补 COUNTRY（换一个维度，不是重复）。
        cur_neut = (settings.get("neutralization") or "").upper()
        # 只试 COUNTRY：Workshop 03 明确「SLOW 或 COUNTRY」，且 PP_CHECK_MAX=5 的槽位有限，
        # 塞三个中性化会把真正有效的分组修法挤掉（实测只留下 sector，country 反而没跑）。
        if cur_neut != "COUNTRY":
            add(expr, {**settings, "neutralization": "COUNTRY"}, "pp_fix_jpn_neut_country")
    if "ROBUST" in diag["fails"]:
        fixed, n = _WRAPPED.subn(lambda m: f"group_zscore({m.group(0)},country)", expr)
        if n:
            add(fixed, settings, "pp_fix_robust_inner_cz")
        if (num(settings.get("truncation")) or 0.08) > 0.02:
            # Workshop 03：收紧 truncation 到 0.015~0.05，压小盘极端权重。分档试，不只 0.05。
            for t in (0.05, 0.03):
                if (num(settings.get("truncation")) or 0.08) > t:
                    add(expr, {**settings, "truncation": t}, f"pp_fix_robust_trunc{int(t * 100):02d}")
        # Workshop 03 §05「convex weight shaping：signed_power(x, 1.5) / tail / quantile 重塑，
        # 压住小盘极端权重」。原来一个都没实现，导致 Robust 挂了只能调 truncation。
        # 只对「最外层是 0~1 区间」的信号加（否则 signed_power 会把量纲搞乱）。
        if _unit_range(expr):
            add(f"signed_power({expr},1.5)", settings, "pp_fix_robust_convex")
            add(f"signed_power({expr},2)", settings, "pp_fix_robust_quad")
    return [c for c in _dedupe(cases, base) if pp_ok(c["expr"])]


# ── 2026-11-27：日本稳健性「换数据集」修法（Workshop 03 §05 的 JPN-5）──────────
# 官方原文：「if a field has sparse Japan coverage (e.g. fnd28 ~0.5 in JPN),
#            switch to higher-JPN-coverage datasets (fundamental23 / fundamental17 /
#            analyst69 / model26 / model77 / shortinterest3)」。
# 本地 fields.sqlite 没有单独的 JPN region（ASI 是合并区），查不到字段级日本覆盖率，
# 所以用官方名单做【数据集级】判断：不在高日本覆盖名单里的库，JPN 挂掉时直接劝退，
# 不再往它身上投修法 —— 实测 67 条 JPN 检查全挂、中位 0.40，正是这个模式。
JPN_STRONG_DATASETS = (
    "fundamental23", "fundamental17", "analyst69", "model26", "model77",
    "shortinterest3", "model25", "model38", "model138", "imbalance5",
    # 经典字段可直接映射进 fundamental23 的别名库
    "pv1", "pv13",
)
# 官方点名的「日本覆盖稀疏」库
JPN_WEAK_DATASETS = ("analyst15", "earnings6", "fnd28", "fundamental28")


def jpn_dataset_verdict(dataset):
    """返回 (ok, reason)。ok=False 表示这个库在日本大概率没信号，不值得再投 JPN 修法。"""
    ds = (dataset or "").lower()
    if ds in JPN_WEAK_DATASETS:
        return False, f"{ds} 是官方点名的日本低覆盖库（analyst15 USA 0.99→ASI 0.39）"
    if ds in JPN_STRONG_DATASETS:
        return True, f"{ds} 在 Workshop 03 的高日本覆盖名单里"
    return True, f"{ds} 不在已知弱库里，继续试"


def _after_pp_shape(family, ctx):
    family["pc_phase"] = None
    checks = family.get("pp_checks") or {}
    base, before = family["base"], family.get("pp_diag") or {"fails": []}
    band, weight = ctx.get("band", TVR_BAND), ctx.get("theme_weight", 0.5)
    pool = {r["alpha"]: r for r in family.get("shape_rows", []) + [base]}

    def diag_of(alpha):
        return before if alpha == base["alpha"] and alpha not in checks else pp_diagnose(checks.get(alpha))

    def rank_key(row):
        d = diag_of(row["alpha"])
        n = len(before["fails"]) + 0.5 if d is None else len(d["fails"])
        return (-n, score(row, band, weight))

    effects = []
    for alpha, row in (family.get("pp_rows") or {}).items():
        if not str(row.get("mechanism") or "").startswith("pp_fix"):
            continue
        d = pp_diagnose(checks.get(alpha)) or {}
        effects.append({"fix": row["mechanism"], "field": family["field"], "dataset": family["dataset"],
                        "alpha": alpha, "parent": base["alpha"], "expr": row.get("expr"),
                        "sharpe": num(row.get("sharpe")), "fitness": num(row.get("fitness")),
                        "jpn_before": (before.get("jpn") or [None, None])[1], "jpn_after": (d.get("jpn") or [None, None])[1],
                        "fails_before": before["fails"], "fails_after": d.get("fails")})
    best = max(pool.values(), key=rank_key)
    _set_base(family, best)
    now = diag_of(best["alpha"])
    if now is not None:
        family["pp_diag"] = now
    if now and "JPN" in now["fails"]:
        value = (now.get("jpn") or [None, None])[1]
        if value is None or value < PP_JPN_DEAD:
            tried = "、".join(e["fix"] for e in effects) or "无可用修法"
            shown = "未给值" if value is None else f"{value:.2f}"
            # Workshop 03 §05 JPN-5：如果这个库本身就是官方点名的「日本低覆盖库」，
            # 说明不是表达式的问题，是数据源在日本没信号 —— 换修法只会继续烧配额。
            ok_ds, why = jpn_dataset_verdict(family.get("dataset"))
            tail = "；" + why if not ok_ds else ""
            return {**_close(family, "FINAL_FAIL", f"{'、'.join(now['names'])} 修不上：最好 {shown}（门槛 1.0）；"
                                                   f"已试 {tried}{tail}"), "pp_effects": effects}
    out = _group_stage(family, ctx)
    out["pp_effects"] = effects
    return out


def _arm_pool(family, ctx, keys):
    """免费模式（额度用完、跑 Alphas = 0 字段）下只留不引入付费字段的分支，例如 bucket(rank(cap)) / close / volume 都不行。"""
    ok = ctx.get("expr_ok") or (lambda family, expr: pp_ok(expr))
    base = family["base"]["expr"]
    return tuple(k for k in keys if ok(family, arm_expr(k, base)))


def _group_stage(family, ctx):
    best = family["base"]
    pool = _arm_pool(family, ctx, group_arms())
    if not pool:
        return final_request(family, ctx)
    arms = select_arms(ctx.get("arms", {}), pool, ctx.get("group_k", 4))
    cases = [_case(arm_expr(a, best["expr"]), best["settings"], "group", "GROUP",
                   parent=best["alpha"], arm=a) for a in arms]
    return {"next": "GROUP", "cases": cases}


def _after_branch(family, rows, ctx):
    stage = family["stage"]
    base = family["base"]
    base_fit = num(base.get("fitness")) or 0.0
    updates = []
    for row in rows:
        if row.get("arm"):
            ok = (usable(row, (0.0, -99)) and num(row["fitness"]) >= base_fit + 0.05
                  and (num(row.get("turnover")) or 1) <= TVR_MAX)
            updates.append((row["arm"], bool(ok)))
    best = _best_of(family, rows, ctx)
    _set_base(family, best)
    # 2026-11-26 实测修正：门控不再「一律试」。
    # 42 个门控在 168 条 timing 批上的同字段配对结果：ΔSharpe 中位数转正的 0 个。
    # 所以只在「换手真的越界」时才试，且只试 GATE_GOOD 里那一个。
    # 换手在带内时门控只会白烧 3 条 FULL（原来每族都烧）。
    lo, hi = ctx.get("band", TVR_BAND)
    trig = GATE_TRIGGER_TVR if GATE_TRIGGER_TVR is not None else hi
    tvr_best = num(best.get("turnover"))
    needs_gate = tvr_best is not None and tvr_best > trig
    gate_keys = tuple(f"gate|{g}" for g in GATE_GOOD)
    gate_pool = _arm_pool(family, ctx, gate_keys) if (stage == "GROUP" and needs_gate) else ()
    if gate_pool:
        arms = select_arms(ctx.get("arms", {}), gate_pool, ctx.get("gate_k", len(gate_keys)))
        cases = [_case(arm_expr(a, best["expr"]), best["settings"], "gate", "GATE",
                       parent=best["alpha"], arm=a) for a in arms]
        return {"next": "GATE", "cases": cases, "arm_updates": updates}
    return {**final_request(family, ctx), "arm_updates": updates}


def final_request(family, ctx, only_stage=None):
    band, weight = ctx.get("band", TVR_BAND), ctx.get("theme_weight", 0.5)
    region = ctx.get("region")
    pool = [r for r in family.get("full_rows", [])
            if final_eligible(r, region) and (only_stage is None or r.get("stage") == only_stage)]
    pool.sort(key=lambda r: score(r, band, weight), reverse=True)
    chosen, exprs = [], set()
    for row in pool:
        if row["expr"] in exprs:
            continue
        exprs.add(row["expr"])
        chosen.append(row)
        if len(chosen) == 3:
            break
    if not chosen:
        best = family.get("base") or {}
        near = usable(best, prof("near", NEAR_MISS))
        line = final_min(region)
        # 措辞要点：1.58 是平台的 LOW_SHARPE 警告线，不是进门线，别让面板读成「没到提交标准」。
        # 非 USA 区还要说清「门槛已按地区放宽」，否则面板上看不出为什么还差一点。
        tail = "" if (region or "USA").upper() == "USA" else f"（{region} 已按小池放宽）"
        return _close(family, "NEAR" if near else "EXHAUSTED",
                      f"最好 {fmt(best)}，未达终审线 {line[0]}/{line[1]}{tail}"
                      f"（平台 1.58 只是 LOW_SHARPE 警告）", handoff=near)
    family["final_rows"] = {r["alpha"]: r for r in chosen}
    return {"next": "FINAL_WAIT", "final_request": [r["alpha"] for r in chosen]}


def leg_cases(family, parent, legs):
    """杠杆④：父式 + 同数据集「不同词干」的信号（同族腿实测压不动 PC）。每条只加一条腿；首腿再试 0.5 权重。"""
    cases = []
    for i, leg in enumerate(legs[:LEG_MAX]):
        weights = (1.0, 0.5) if i == 0 else (1.0,)
        for w in weights:
            term = f"rank({leg['expr']})" if w == 1.0 else f"{w}*rank({leg['expr']})"
            cases.append({**_case(f"rank({parent['expr']})+{term}", parent["settings"],
                                  f"leg_{leg['source']}_w{w}", "LEG", parent=parent["alpha"]),
                          "extra_fields": [leg["field"]], "leg_pc": leg.get("pc")})
    return _dedupe(cases, parent)


def _after_leg(family, rows, ctx):
    region = ctx.get("region")
    line = final_min(region)
    if not any(final_eligible(r, region) for r in rows):
        best = max((r for r in rows if usable(r, line)), default=None,
                   key=lambda r: score(r, ctx.get("band", TVR_BAND), ctx.get("theme_weight", 0.5)))
        # 措辞不再写 1.58/1.0：那是平台的 LOW_SHARPE/LOW_FITNESS 警告线，不是我们的进门线，
        # 面板上看到 1.58 会误以为「离提交还差很远」。这里报真正用的地区门槛。
        return _close(family, "NEAR", f"终审只差相关性；加腿 {len(rows)} 条未达 "
                      f"{line[0]}/{line[1]}（最好 {fmt(best)}）", handoff=True)
    return final_request(family, ctx, only_stage="LEG")


def fmt(row):
    if not row:
        return "无"
    return (f"{row.get('alpha')} sh {num(row.get('sharpe')) or 0:.2f} "
            f"fit {num(row.get('fitness')) or 0:.2f} tvr {(num(row.get('turnover')) or 0) * 100:.1f}%")


# 这几项对没提交过的 alpha 一直是 PENDING（提交时平台才算），不能当成「未过」也不能一直等：
# 只在真的 FAIL 时才算失败（WorkBuddy 2026-11-25 指出；11-24 夜里有 11 个家族只因这些 PENDING 被判 FINAL_FAIL）。
# 终审必须拿到的平台检查（2026-11-25 实测 30 条 FULL 详情里每条都有）和尾段年份，缺了就算「未出」，不能判 READY
REQUIRED_CHECKS = ("LOW_SHARPE", "LOW_FITNESS", "LOW_TURNOVER", "HIGH_TURNOVER", "CONCENTRATED_WEIGHT",
                   "LOW_SUB_UNIVERSE_SHARPE")
TAIL_YEARS = 2
SUBMIT_TIME_CHECKS = {"DATA_DIVERSITY", "REGULAR_SUBMISSION", "MATCHES_THEMES", "QUOTA",
                      "ALPHA_SUBMISSIONS_QUOTA", "DATA_OVERUSE"}


def final_verdict(detail, pc, sc, yearly):
    """终审：平台硬项 + PC + SC + 尾段年份。不提交，只给结论。"""
    fails, pending = [], []
    detail = detail or {}
    from tools.anomaly_audit import classify as activity
    audit = activity(dict(detail, yearly=yearly))
    if audit['state'] == 'ANOMALY':fails.append('ANOMALY')
    elif audit['state'] == 'REVIEW':pending.append('ANOMALY_REVIEW')
    from delivery_quality import evaluate
    quality = evaluate(detail)
    fails += ["DELIVERY_" + key.upper() for key in quality["below"]]
    pending += ["DELIVERY_MISSING_" + key.upper() for key in quality["missing"]]
    if (detail.get("mode") or "").upper() != "FULL":
        fails.append("NOT_FULL")
    present = detail.get("checks") or {}
    ignore = set(prof("ignore_checks", ()))
    fails += [name for name, item in present.items() if item and item[0] == "FAIL"]
    pending += [f"MISSING_{name}" for name in REQUIRED_CHECKS if name not in present and name not in ignore]
    pending += [f"NOT_PASS_{name}" for name in REQUIRED_CHECKS if (present.get(name) or [None])[0] != "PASS"]
    for pattern in prof("required_patterns", ()):
        if not any(pattern in name for name in present):
            pending.append(f"MISSING_{pattern}")
    if prof("kind") == "power_pool":
        line = prof("pass", (SHARPE_MIN, FITNESS_MIN))
        if (num(detail.get("sharpe")) or 0) < line[0]:
            fails.append("PP_SHARPE")
    for name, (result, value, limit) in present.items():
        if name in ("PROD_CORRELATION", "SELF_CORRELATION", "POWER_POOL_CORRELATION") or name in ignore:
            if name == "POWER_POOL_CORRELATION" and result == "FAIL":
                fails.append(name)
            continue
        if result == "FAIL":
            fails.append(name)
        elif result in ("PENDING", "ERROR") and name not in SUBMIT_TIME_CHECKS:
            pending.append(name)
    margin = num(detail.get("margin_bp"))
    long_, short = detail.get("long"), detail.get("short")
    # 🔴 2026-11-28 修（Claude 审查）：这三项缺失时原来是「静默通过」——
    # margin 读不到就不查厚度、long/short 读不到就不查多空平衡、换手读不到就按 0 算。
    # 判定层不能把「没读到」当成「没问题」：读到了 detail 却缺字段，说明这条回执不完整，
    # 该挂 pending 等下次补，而不是悄悄放行。
    if present and (margin is None or long_ is None or short is None
                    or num(detail.get("turnover")) is None):
        pending.append("DETAIL_INCOMPLETE")
    if margin is not None and margin < 1.0:
        fails.append("MARGIN")
    if long_ and short and not 0.34 <= long_ / short <= 3.0:
        fails.append("LONG_SHORT_BALANCE")
    if (num(detail.get("turnover")) or 0) > TVR_MAX:
        fails.append("HIGH_TURNOVER")
    pc, sc = num(pc), num(sc)
    # 🔴 2026-11-28 修（Codex 审查 #2）：原来这里完全无视平台的 result，只用自写的 0.70 数值线：
    #   ① 平台已经判 FAIL 的 PROD/SELF_CORRELATION 被 continue 跳过 ⇒ 只要本地 pc 读不到就落成
    #      pending 而不是 FAIL，Power Pool 更是直接放行 ⇒ 误放；
    #   ② 平台明确判 PASS（说明过了平台那条线，limit 可能不是 0.70）仍被我们的 0.70 改判 FAIL ⇒ 误杀。
    # 现在的口径：**平台结论优先，内部 0.70 只打档不否决**。
    #   - 平台 FAIL            → fails
    #   - 平台 PASS 但超 0.70  → 不否决，记 notes（pc_tier 已经是 DEAD，面板看得见）
    #   - 平台没结论（PENDING/ERROR/缺失）→ 用本地读数；本地也没有 ⇒ pending
    def _res(name):
        return (present.get(name) or (None, None, None))[0]

    pc_res, sc_res = _res("PROD_CORRELATION"), _res("SELF_CORRELATION")
    notes = []
    if prof("kind") == "power_pool" and _res("POWER_POOL_CORRELATION") != "PASS":
        pending.append("POWER_POOL_CORRELATION")
    if pc_res == "FAIL":
        fails.append("PROD_CORRELATION")
    elif pc is None:
        pending.append("PROD_CORRELATION")
    elif pc_res == "PASS":
        if pc > PC_OK:
            notes.append(f"PC {pc:.4f} 过平台线但高于内部 {PC_OK}（不否决，只打 DEAD 档）")
    elif pc > PC_OK:
        fails.append("PROD_CORRELATION")
    # 可交线（不改 FAIL 判定，只打档）：GOOD=值钱，THIN=能过但不值钱，DEAD=超硬门
    pc_tier = (None if pc is None else
               "DEAD" if pc > PC_OK else
               "THIN" if pc > PC_GOOD else "GOOD")
    if sc_res == "FAIL":
        fails.append("SELF_CORRELATION")
    elif sc is None:
        pending.append("SELF_CORRELATION")
    elif sc > SC_OK:
        fails.append("SELF_CORRELATION")
    tail = {}
    for year, sharpe in (yearly or []):
        tail[int(year)] = num(sharpe)
    known = sorted(y for y, v in tail.items() if v is not None)
    if len(known) < TAIL_YEARS:
        pending.append("YEARLY")
    elif any(tail[y] <= 0 for y in known[-TAIL_YEARS:]):
        fails.append("TAIL_DEAD")
    status = "FAIL" if fails else ("PENDING" if pending else "READY")
    return {"status": status, "fails": sorted(set(fails)), "pending": sorted(set(pending)),
            "pc": pc, "sc": sc, "pc_tier": pc_tier, "notes": notes,
            "tail": {str(k): v for k, v in sorted(tail.items())[-3:]}}


def after_final(family, verdicts, ctx):
    """终审结果回来：先记加腿的 PC 实测效果，再走判定。"""
    effects = []
    if family.get("legged") and not family.get("leg_scored"):
        family["leg_scored"] = True
        before = num(family.get("leg_parent_pc"))
        effects = [{"lever": "leg", "mechanism": "leg", "field": family["field"],
                    "dataset": family["dataset"], "pc_before": before, "pc_after": v.get("pc"),
                    "alpha": a} for a, v in verdicts.items() if v.get("pc") is not None]
    out = _after_final(family, verdicts, ctx)
    if effects:
        out["pc_effects"] = effects
    return out


def _pc_key(pc):
    """挑父 alpha 用的 PC 排序键：PC 恰好 0.0 不能被 `or 1.0` 当成 1.0（Claude 审查 2026-11-28）。"""
    v = num(pc)
    return 2.0 if v is None else v


def _after_final(family, verdicts, ctx):
    """verdicts: alpha → final_verdict 结果。只差相关性 ⇒ 加腿一次；仍不过 ⇒ 交 WorkBuddy。"""
    family.setdefault("finals", []).append(verdicts)
    family["final"] = verdicts
    ready = [a for a, v in verdicts.items() if v["status"] == "READY"]
    if ready:
        return _close(family, "READY", f"{len(ready)} 条全项通过：{', '.join(ready)}", ready=ready)
    pc_values = [v["pc"] for v in verdicts.values() if v.get("pc") is not None]
    low_pc = min(pc_values) if pc_values else None
    reasons = sorted({f for v in verdicts.values() for f in v["fails"] + v["pending"]})
    corr_only = [a for a, v in verdicts.items()
                 if v["fails"] and set(v["fails"]) <= CORR_CHECKS and set(v["pending"]) <= CORR_CHECKS]
    if corr_only and not family.get("legged") and lever_allowed("leg", family, ctx):
        rows = family.get("final_rows") or {}
        parent = min((rows[a] for a in corr_only if a in rows),
                     key=lambda r: _pc_key(verdicts[r["alpha"]].get("pc")), default=None)
        legs = (ctx.get("legs_for") or (lambda f: []))(family) if parent else []
        cases = leg_cases(family, parent, legs) if legs else []
        if cases:
            family["legged"] = True
            family["leg_parent"] = parent["alpha"]
            family["leg_parent_pc"] = verdicts[parent["alpha"]].get("pc")
            return {"next": "LEG", "cases": cases, "dataset_pc": low_pc}
    # 用户最新规则：PC 未明确通过只能待核验，绝不标为可提交。
    pending_only = all(not v["fails"] and set(v["pending"]) <= CORR_CHECKS for v in verdicts.values())
    if pending_only:
        return _close(family, "PC_UNKNOWN", "终审相关性未算出：" + "、".join(reasons),
                      handoff=True, dataset_pc=low_pc)
    tag = "（已加腿）" if family.get("legged") else ("（无可用腿）" if corr_only else "")
    clean = sorted(a for a, v in verdicts.items() if not v["fails"])
    if clean:                          # 有一条没有任何硬项失败、只差读数：不能因为同族别的 alpha 挂了就判整族未过
        waiting = sorted({f for a in clean for f in verdicts[a]["pending"]})
        return _close(family, "PC_UNKNOWN", f"{'、'.join(clean)} 无硬项失败，读数未出齐：" + "、".join(waiting) + tag,
                      handoff=True, dataset_pc=low_pc, clean=clean)
    hard = sorted({f for v in verdicts.values() for f in v["fails"]})
    waiting = sorted({f for v in verdicts.values() for f in v["pending"]} - set(hard))
    if not hard:                       # 没有任何一项真的 FAIL，只是有读数没出来：不下「未过」的结论
        return _close(family, "PC_UNKNOWN", "终审读数未出齐：" + "、".join(waiting) + tag,
                      handoff=True, dataset_pc=low_pc)
    words = "终审未过：" + "、".join(hard) + (f"（另有未出：{'、'.join(waiting)}）" if waiting else "")
    return _close(family, "NEAR" if corr_only else "FINAL_FAIL", words + tag,
                  handoff=bool(corr_only), dataset_pc=low_pc)


def dataset_blocked(stats, free=False):
    """数据集级先验：长期零种子才跳过。PC 只记录不封库（一阶 PC 不代表调整后的 PC）。

    🔴 2026-11-28 用户定：**免费池完全不封库**。
      理由是金标准（P3）：免费字段（Alphas=0）既不占 5000 额度、也不消耗请求配额，
      跑一条的成本是「时间」而不是「额度」。而 worker 在免费阶段如果不跑就是纯 idle，
      「时间」本来就是沉没的。用「效率」理由砍掉 80% 的免费字段毫无意义 ——
      实测 2449 个免费字段里 1946 个被库干涸一刀切（analyst_consensus 一个库清单 1603 个，
      只因前 54 个没出种子就整库封死，剩下 1549 个连试都没试）。
      ⇒ free=True 时永远返回 None（不封库）。付费池仍按 DATASET_DRY=12 封，省的是真金白银的额度。
    """
    if free:
        return None
    if stats.get("fields", 0) >= DATASET_DRY and stats.get("seeds", 0) == 0:
        return "DATASET_DRY"
    return None


def field_identifiers(expr):
    """表达式里作为数据字段出现的标识符（后面不跟 '(' 也不跟 '='）。"""
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*|'[^']*'|\"[^\"]*\"|\S", expr)
    out = set()
    for i, tok in enumerate(tokens):
        if not re.match(r"[A-Za-z_]", tok):
            continue
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if nxt in ("(", "="):
            continue
        out.add(tok)
    return out


SUPPORT_FIELDS = {"currency", "country", "exchange", "sector", "industry", "subindustry",
                  "market", "split", "adjfactor"}


def uses_only(expr, allowed):
    """表达式里的数据字段全在 allowed（平台 Alphas = 0 清单）+ PV1 支撑字段里 ⇒ 不占每日配额。"""
    return bool(allowed) and field_identifiers(expr) <= (set(allowed) | SUPPORT_FIELDS)


def is_free(expr, field, alphas):
    """throughput.md §0：只用 alphas=0 字段 + PV1 支撑字段的模拟不占每日配额。"""
    if alphas != 0:
        return False
    return field_identifiers(expr) <= ({field} | SUPPORT_FIELDS)
