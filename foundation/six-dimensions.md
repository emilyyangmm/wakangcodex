# 六维 Tie-breaker（同分排序依据）—— 选靶与批次设计的硬约束

> **这是"总章"级原则**：它不决定一条 alpha 能不能交，但决定你交 100 条之后
> 等级/排名/奖金走到哪。**同一个 Sharpe，六维不同，结果差一个档次。**
>
> ⚠️ **下表是「你自己 2026-Q4 的当前读数」，不是门槛、不是基准。**
> 用户的评价：**"我的数据并不好看"** —— 所以这些数字是要被改善的对象，不是要达到的标准。
> 数据来源：平台 `Tie breaker criteria` 面板（2026-Q4，10-01 ~ 12-31）截图。

---

## 0. 最重要的一条：这些计数只在「提交」时结算

- 模拟（simulation）**不涨** `Fields used` / `Operators used`。
  实证：旧记录里 **240 条模拟 / 104 个字段之后 `dataFieldsUsed` 仍是 27**。
- 所以：**今天跑 63 条模拟，六维贡献 = 0**（除非交出去了）。
- ⇒ 想改善六维，唯一办法是**多提交，且每条用不同字段/不同算子**。

---

## 1. 六个指标、方向、以及你当前的值

| # | 指标 | 你的当前值 | 方向 | 含义 |
|---|---|---:|---|---|
| 1 | **Operators per Alpha** | 4.3 | **越低越好** | 单条 alpha 的算子数 |
| 2 | **Operators used** | 22 | **越高越好** | 全账户提交过的**不同**算子总数 |
| 3 | **Fields per Alpha** | 3.15 | **越低越好** | 单条 alpha 的字段数 |
| 4 | **Fields used** | 121 | **越高越好** | 全账户提交过的**不同**字段总数 |
| 5 | Community activity | 19.3 | 越高越好 | 社区活跃度（发帖/讨论/复现） |
| 6 | Max simulation streak | 43 | 越高越好 | 连续模拟天数（中断会重置） |

**一句话记法：单条要简，整体要杂。**

### 1.1 ⭐ 权威口径：`GET /users/self/consultant/summary`

这一条 API 就返回六维的真实值（不用看截图、不用猜）：

```json
"current": {"alphaCount": 63, "pyramidCount": 11,
            "operatorCount": 22, "operatorAvg": 4.3,
            "fieldCount": 121, "fieldAvg": 3.15,
            "communityActivity": 19.3, "maxSimulationStreak": 43,
            "combinedAlphaPerformance": 0.7}
```

查询：`.\py.cmd tools\get.py /users/self/consultant/summary --full`

### 1.2 季度对比（2026-11-13 实测）

| 指标 | Q3 | Q4（当前） | 方向 |
|---|---:|---:|---|
| alphaCount | 54 | 63 | 提交量 +9 |
| fieldCount | 50 | **121** | ✅ 覆盖翻倍 |
| **fieldAvg** | **1.22** | **3.15** | 🔴 **变差 2.6 倍** |
| operatorCount | 19 | 22 | 弱增 |
| **operatorAvg** | **2.87** | **4.3** | 🔴 **变差 1.5 倍** |
| communityActivity | 5.5 | 19.3 | ✅ |
| maxSimulationStreak | 19 | 43 | ✅ |
| combinedAlphaPerformance | −0.4 | **0.7** | ✅ 明显改善 |

**这解释了「我的数据并不好看」**：本季度多交了 9 条，但**单条平均字段 1.22→3.15、
算子 2.87→4.3**，是被少数"重家伙"（例如 9 字段 / 34 算子的 `blaZldk6`）拖上去的。

⚠️ 这两项是**季度累计平均**，交出去就改不回来；只能靠后续多交"1 字段 / 3~5 算子"的轻 alpha 拉回。
⇒ 下季度从第一天就要压 per-alpha。

实证（同一天、同一账户）：

| alpha | `operatorCount` | 字段数 | 评价 |
|---|---:|---:|---|
| **`GrmA3j6J`** | **6** | 1 | ✅ 合理 |
| `blaZldk6`（已 ACTIVE） | **34** | 9 | ❌ **反面教材** |

`blaZldk6` 虽然 Sharpe 1.71 过线并提交成功，但它 `group_rank`×8、`ts_backfill`×8、
`vec_avg`×2、`ts_regression`×2 —— **34 个算子、9 个字段**，是六维上的重度扣分项。
⇒ **"过了门槛"不等于"该当模板"**。以后凡是要抄的结构，先查它的 `operatorCount` 和字段数。
（与 `memory/alpha-diversity-doctrine.md` 的旧结论一致，这里给出面板上的真实读数。）

### 怎么判断"好看"：三个可算的目标

| 项 | 现在 | 可操作的短期目标 | 理由 |
|---|---:|---|---|
| Fields used | 121 | **每次提交 +1 个新字段** ⇒ 一个月 +20~30 | 这是最可控的一项，且不必牺牲质量 |
| Operators used | 22 | **每批介绍 2~3 个没用过的算子** | 账户有 84~103 个算子，只用了 22 个 |
| Fields/Alpha | 3.15 | **压到 ≤2** | 单字段结构完全够用（我们已验证 1 字段能到 2.64） |

---

## 2. 为什么这六维重要

平台的等级晋升、同分排序、部分奖金分配，在 Sharpe/Fitness 相同的情况下就是按这张表比。
所以存在一个反直觉的结论：

> **交一条"用了 8 个算子、5 个字段、Sharpe 1.9"的 alpha，
> 不如交三条"各用 2 个算子、1 个字段、Sharpe 1.6"的 alpha。**

前者在 1、3 两项扣分，后者在 2、4 两项加分，而 Sharpe 门槛只要过线即可。

---

## 3. 对批次设计的直接约束

| 要求 | 做法 | 反例 |
|---|---|---|
| 压低 `Operators per Alpha` | 单条只保留必要算子；能 3 个算子解决不要 5 个 | 情绪线 T3 用了 5 个算子才 1.6 |
| 抬高 `Operators used` | **同一批里故意用不同结构**（`ts_delta` / `ts_zscore` / `ts_rank` / `ts_regression` / `winsorize` 分开用在不同的 alpha 上） | 今天 6 批都是同一个 `ts_delta` 骨架 ⇒ 算子数一个没涨 |
| 压低 `Fields per Alpha` | 单条只用 1~2 个字段 | 多腿集成（10+ 字段）在这项上极差 |
| 抬高 `Fields used` | **每条 alpha 换一个新字段**（u=0 优先），交掉就换 | 同一字段换窗口/换 decay 重复交 ⇒ 字段数不涨 |
| 保住 streak | 每天至少发一条模拟（提交更稳），不要断 | 断一天 = 该项重置 |

---

## 4. 我们目前的实际位置（自查）

- `Fields per Alpha` = **1**（远优于 3.15）
- `Operators per Alpha` = **4~5**（与 4.3 基本持平，还有压缩空间）
- `Fields used`：今天用了 **7 个**新字段（全部 u=0）
- `Operators used`：今天**只用了 7 个不同算子**
  （`group_rank / ts_delta / vec_avg / power / rank / ts_regression / ts_backfill`），
  对照平台 22 个 ⇒ **这是最明显的缺口**

自查命令：

```bash
python tools/six_dim.py                 # 扫描全部批次，列出算子/字段覆盖
python tools/six_dim.py 20_batches/us30_l.json   # 只看一批
```

---

## 5. 由此得出的下一阶段策略

1. **不要再连续 6 批发同一个骨架**。每批至少换 1~2 个算子
   （候选：`ts_zscore` / `ts_rank` / `winsorize` / `ts_decay_linear` / `ts_mean` / `vector_neut` / `group_zscore`）。
2. **每条 alpha 一个 u=0 字段**，交掉就换，不重复。
3. **宁可多条弱的，不要一条强的**——只要每条都过线。
4. **每天保底一条模拟**，别断 streak。
