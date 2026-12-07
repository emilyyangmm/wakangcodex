# 四类 Alpha 与三条通道 —— 为什么「1.3 过了、1.57 不过」

> 这是新手最容易蒙的地方，也是 AI 最容易编的地方。
> 本文只写**本项目实测过**的；没测过的一律标 📌待核，不许推断。

---

## 0. 一句话解释那个困惑

**不是平台有两个 Sharpe 阈值，而是四个彼此独立的轴同时在起作用：**

| 轴 | 取值 | 影响什么 |
|---|---|---|
| **通道** | REGULAR / PP / PPAC | 完全不同的门槛集合 |
| **类型** | REGULAR(单) / SUPER / REGION_AGNOSTIC | 能否被组合、占几个配额、算几个塔 |
| **主题** | 命中 / 未命中 | 能否走 PP；乘数 1X~3X |
| **数据形态** | 单数据集(ATOM) / 多数据集 | PP 是否豁免 PC |

所以：
- 一条 **1.3 但过了** 的 Alpha，多半是走了 **PP 通道**（Sharpe 只要 ≥1.0）或命中了主题；
- 一条 **1.57 却没过** 的，多半是走 REGULAR，且真正卡它的是 `PC / ROBUST / IS_LADDER / 2Y`，**不是 Sharpe**。

> ⚠️ 最关键的反直觉：**Sharpe 从来不是主要的杀手。**
> 本项目实测：40 条已提交里 Sharpe 一道没挂（40/40），挂得最多的是 2Y（19 条）；
> 另一条 sh **2.80** 的候选仍然交不了（PC 0.7873 + IS_LADDER 1.03）。

### 0.1 同一个数值，换个读法结论就变（2026-11-12 实测）

| 读法 | alpha | 数值 | 结果 |
|---|---|---|---|
| `/alphas/{id}` 的 `is.checks` | `9ql1gwbo`（未提交，sh 1.30） | LOW_SHARPE 1.30 | **WARNING** |
| `/alphas/{id}` 的 `is.checks` | 同上 | IS_LADDER 1.08 | **WARNING** |
| `/alphas/{id}/check` | `N1Pw85r7`（未提交，sh 1.66） | IS_LADDER 1.33 | **FAIL** |

⇒ **WARNING ≠ 能交**。两条读路径的 severity 不一致，交前必须用 `/check` + 提交页复核。
⇒ 这也是「1.3 过了、1.57 不过」的第三个来源：有时根本不是同一个判定在说话。

---

## 0.2 四类 Alpha 总表（RA / ATOM / PPAC / SA）

> 来源：官方文档路径 + 社区帖（2026-11-16 整理）。标 ✅ 的是本项目实测过，
> 标 📌 的是社区口径、未逐条实测。

| 类型 | 判定条件 | 检测/门槛 | 页面标签 | 配额与收益 |
|---|---|---|---|---|
| **RA**（Regular） | 表达式内**算子 + 字段 ≤ 64** | 全部检测：IS Ladder / Sub-Universe / 权重集中度 / Prod Correlation | 无 | 每天 4 条 |
| **ATOM** | 所有数据字段来自**同一个数据集**（`industry`/`country` 等 group 字段**豁免**） | **放松 IS Ladder**，只要求通过最近两年的 **2-Year Sharpe** | **Single Dataset Alpha** | 与 RA 同一配额 |
| **PPAC**（PowerPoolAlpha） | **≤3 个字段、≤8 个算子**（group 字段不计）；中性化须为风险中性化之一 | 只数 PPA 名单项：**Sharpe > 1** + Sub-Universe + **PPAC 池自相关 < 50%**（或领先 10%） | **PowerPoolAlpha** | 见下方 quota |
| **SA**（SuperAlpha） | 已提交 Alpha 数 **≥ 100** | 由自建 Alpha 组合；Genius 可用他人组件 | Super Alpha | **+1 条/天**（不占常规 4 条）；**$1~$60/天** |

### RA（Regular Alpha）
- 最自由：算子+字段只要不超过 **64** 个就能提交
- 必须过**全部**检测（这是最严的一条路）

### ATOM（单数据集）
- 2024 年引入（最初用于比赛，后沿用）
- **豁免 group 字段**：`industry`、`country` 等不算进数据集限制
- **最大优惠：放松 IS Ladder 测试，只需近两年 2-Year Sharpe**
- **官方设计逻辑：单一数据集字段类型统一 ⇒ 降低混信号风险 ⇒ OS 更稳 ⇒ 提升 VF**
- 📌 推论（对我们最重要）：**ATOM 不只是"好看"，它同时给了更松的检测 + 更高的 VF**

### PPAC（PowerPoolAlpha）
**官方任务书原文（2026-11-16 用户提供，以此为准）**

> Create a single alpha that meets all of the following criteria simultaneously:
> - Uses **8 or fewer operators**
> - Uses **3 or fewer data fields**
> - Achieves a **Sharpe ratio of 1.0 or higher**
> - **Passes other submission criteria, including Fitness, Turnover, Weight Distribution, and the Sub-universe test**
> - Has a **self-correlation below 0.5** when compared to the alphas in your **Power Pool**

⇒ 与旧记录的差异（已修正）：
- ❌ 旧记「PPAC 豁免 `LOW_FITNESS`」 → **错**。官方明确要求 Fitness 通过。
- ❌ 旧记「SC < 0.70」 → **错**。PPAC 的自相关门槛是 **< 0.50**，且比的是**自己 Power Pool 里的 alpha**。
- ✅ 只有 `PROD_CORRELATION`（生产池相关）与 `IS_LADDER` 不在该清单里。

**其余规则（社区帖 + 官方文档）**

| 条件 | 值 |
|---|---|
| 算子 / 字段 | ≤ 8 / ≤ 3（`industry`/`country` 等 group 字段**不计入**） |
| 中性化 | 2025-11 起必须是风险中性化之一：`RAM` / `STATISTICAL` / `CROWDING` / `FAST` / `SLOW` / `SLOW_AND_FAST` |
| 提交后标签 | **PowerPoolAlpha** |
| 配额 | 新顾问前 3 个月无限制；3 个月后 `PPA+ATOM` 或 `PPA+REGULAR` 或三者兼具 ⇒ 无限制；**仅有 PPA** ⇒ 1 条/天 + 每 region 每月 10 个 |
| 主题 | **必须命中 Power Pool Theme**，否则提交页报 `Pure Power Pool submission does not match any Power Pool Theme` |

> ⚠️ 实测（2026-11-16）：`6XMYKY05` 满足上面**全部数值项**（2 字段 / 3 算子 / Sharpe 2.25 /
> fitness 1.21 / 换手 27.36% / SUBU 1.25 / SC 0.4992 / CROWDING），仍被主题挡下。
> 而 `GrmA3j6J`（PC 0.7148 豁免通过）能命中主题。
> ⇒ **推测：主题匹配要求 alpha 先通过 REGULAR 检查（含 PC）。** 待验证。

### SA（SuperAlpha）
- 前提：**已提交 Alpha ≥ 100**（本项目 ACTIVE 156 ✅ 已满足）
- 独立配额：**每天 1 条，不占常规 4 条**
- 收益：**每日额外 $1 ~ $60**
- 📌 社区建议：**VF 高之后再提交**，加成更高、更容易拿满 $60

> 🔑 把四类放在一起看，结论很清楚：
> **新人和 AI 最容易犯的错是用 RA 的门槛（1.58 + IS_Ladder）去判所有候选，**
> 而平台另给了两条更松的路——**ATOM（免 IS_Ladder）**和**PPAC（Sharpe 只要 1）**。

---

## 1. 三条通道的门槛（已实测）

### REGULAR（常规）
全部检查项的 `result == FAIL` 即挂。核心项：

| 检查项 | 线 | 备注 |
|---|---|---|
| `LOW_SHARPE` | 1.58 | 相对回测终点，不是"最近两年" |
| `LOW_FITNESS` | 1.0 | `fit = sh × √(margin_bp × 0.0504)` |
| `LOW_ROBUST_UNIVERSE_SHARPE` | 1.0 | 小 universe 上最普遍的杀手 |
| `IS_LADDER_SHARPE` | 1.58 | **分段不匀**，近年衰减的标志 |
| `LOW_2Y_SHARPE` | 1.58 | 最常见杀手 |
| `PROD_CORRELATION` / `SELF_CORRELATION` | 0.70 | 相对**当前生产池**动态重算 |
| `LOW_SUB_UNIVERSE_SHARPE` | 比例 | 见 `gates.SUBU_RATIO` |
| `HIGH_TURNOVER` | IND 0.40 / 其余 0.70 | 见 `gates.TURNOVER_CAP` |

### PP / PPAC（Power Pool）
**只数 PPA 名单里的项**（`channels.PPA_CHECKS`），另外还要满足：

| 条件 | 值 |
|---|---|
| Sharpe | ≥ **1.0** |
| PPC（Pool 自相关，不是 PC） | < **0.50** |
| 算子数 / 字段数 | ≤ 8 / ≤ 3 |
| 换手 | 1% ~ 70% |
| 主题 | **必须命中**，否则 403 |
| ATOM（PPAC 额外） | 单数据集 |
| **中性化（2025-11 起新增）** | 必须是风险中性化之一：`RAM / STATISTICAL / CROWDING / FAST / SLOW / SLOW_AND_FAST` |

**被豁免的**：`LOW_FITNESS`、`PROD_CORRELATION`、`IS_LADDER`、与池内 alpha 的自相关。
实测证据：`QP732PMr` fitness 0.88 < 1.0 照样进池。

> ⚠️ **2026-11-16 新增（来源：社区帖，待实测）**：PPAC 从 2025-11 起要求
> **中性化必须在风险中性化名单内**。我们绝大多数批次用的是 `SUBINDUSTRY` / `INDUSTRY`，
> **按这条规则不能走 PPAC**。要投 PPAC 必须把 neutralization 换成 `STATISTICAL` 等。

### ATOM（单数据集，2024 年引入）

| 项 | 内容 |
|---|---|
| 判定 | 所有数据字段来自**同一个数据集** |
| 豁免 | `industry / country` 等常见 group 字段**不计入**数据集限制 |
| 标签 | 提交后页面显示 **"Single Dataset Alpha"** |
| **检测放宽** | **放松 IS Ladder 测试，只要求通过最近两年的 2-Year Sharpe** |
| 收益 | 官方设计逻辑：单一数据集类型更统一 ⇒ 降混信号风险 ⇒ **提升 OS 稳定性 ⇒ 提升 VF** |

> ⇒ 对我们直接的意义：**ATOM 是我们想要的形态**（可降 PC、提 VF），
> 而且它的门槛比 RA 低（免 IS_Ladder）。做 atom 不只是为了"好看"，是有实际通道优惠。

### Super Alpha（SA）

| 项 | 内容 |
|---|---|
| 启用 | 已提交 Alpha 总数达 **100** 条 |
| 配额 | **每天 1 条，不占常规 4 条** |
| 收益 | 每日额外 **$1 ~ $60**（与表现挂钩） |
| 建议 | **VF 高之后再提交**，收益加成更高、更容易拿满 $60 |

> ✅ 2026-11-16 核对：账户 `ACTIVE` 156 条 > 100 ⇒ 已具备 SA 资格（与实测一致：已有 2 条 SA ACTIVE）。


### 📌 待核
- ~~SUPER ALPHA 的门槛与配额（100 条起？）~~ → **2026-11-16 已确认**：需 ≥100 条已提交；
  1 条/天独立配额；$1~$60/天。本项目 156 条 ACTIVE，已具备资格。
- ~~PPAC「每月一地区」的官方原文~~ → **社区口径已补**（见 0.2），仍未取得官方原文。
- REGION_AGNOSTIC：1 次提交 4 个 Child = 4 个塔，但 Sharpe 门槛仍 1.58 —— 未在 Q4 复测。
- **ATOM 的「2-Year Sharpe」具体线**（是否也是 1.58）—— 未实测，需在提交页确认。
- **PPAC 风险中性化的执行严格度**（是否强制、旧 alpha 是否豁免）—— 未实测。

---

## 2. 六条反直觉实测（每条都有代价）

1. **PC 是"最大值"不是"平均值"。** 组合里只要还留着拥挤字段，PC 就不会降（实测只降 0.023）。
2. **PC/SC 会因我们自己的提交而重算。** 交掉一条后，同腿组 4 条候选 SC 从 0.56~0.70 全部重算到 0.72~0.91。
3. **`> 0.70` 也可能显示 PASS** —— 存在「Sharpe 高出 10%」豁免；但被撞方往往同样高，靠抬 sh 绕不过去。
4. **API 与网页可能不一致。** 实测 `O0AVqrrR` API 15 项 PASS，网页 SC 0.9647。交前必须看网页。
5. **PP 被拒的原因常常不是指标**：`RRejAZLb` 全 PASS，拒因是「Pure Power Pool submission does not match any Power Pool Theme」。
6. **换手落在主题区间 ≠ 能出货。** d85/d92 都精准落进 15~30%，Sharpe 只有 0.5~0.9。

---

## 3. 怎么用

```bash
# 拿到 checks.json 后，一次看三个通道的结论
python tools/query.py check --file 30_runs/<tag>/checks.json --channel PP
```

代码分支在 `foundation/channels.py::assess_channel`，改口径只改那里，不许在批次脚本里另写一套。
