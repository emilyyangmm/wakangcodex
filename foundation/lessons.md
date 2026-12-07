# 实测代价清单（负记忆）—— 同一个错误不犯第二遍

> 本文只收「**已经付过学费、且 foundation 其他文件没写**」的结论。
> 每条都带实测数字和出处；凭印象的东西一律不收。
> 完整原文见 `archive/_NEG_MEMORY.md` / `_TOPIC_pc.md` / `_TOPIC_ops.md` / `_TOPIC_dead.md`。
>
> 与 `gates.py` 的关系：**本文是「为什么」，gates.py 是「是多少」**。判定一律走 gates.py。

---

## 1. 包壳 / 变换毁信号（用之前先看代价）

| 手法 | 实测代价 | 结论 |
|---|---|---|
| `hump()` 压换手 | Sharpe **4.41 → 1.46**，三项 check 全 FAIL | 压换手只允许副腿 / decay |
| `tail` 压 PC（基本面） | ROBUST 全崩 | 基本面**绝不能**加 tail |
| `decay 10` 提 sh | sh 2.77 但 PC **.8493** + PP_THEME FAIL | 提 sh 反而抬 PC |
| `rank()` 外层 | 对连续幅度型是毒药 | 用 `group_zscore` 保幅度 |
| `ts_rank` | risk70 失效、动量毒药、fnd86 sh 崩 1.22 | **只在日频量价有效** |
| `trade_when` | ROBUST .59 | 不用 |
| `ts_zscore` 窗口 200→250→500 | sh 4.04→4.00→3.88 | 甜点在 200 |
| `decay 10` 提 sh（IND） | 换手 **47.3%** 硬超 0.40 | 降 decay 抬换手 |
| 分组层数 4l→5l→6l | sh 4.02→3.76→3.62（只掉 0.4） | ⚠️ 但 SC 大降，见 §4 |

**反直觉**：`ts_regression` 残差化取负号**不是**「翻号即 +3.82」。
`bl6mXVdm` 实测 ROB **−1.25** / LAD **−3.31** / SUBU **−1.87**，五项 FAIL。
⇒ 稳健性项**不随翻号对称**，整体仍是坏的。别拿取负号当候选。

---

## 2. 字段陷阱

- 🔴 **按 `alphaCount` 升序找冷门 = 错**。`al=0` 多是死字段
  （`pv70` 是 VECTOR 换手 0、`univ1` 是 UNIVERSE 类型，根本不能进表达式）。
- 🔴 **低 alphaCount ≠ 蓝海**：`a=1` 的字段单跑 sh 只有 1.91，SUBU 0.41 / ROB 0.63 全崩。
  ⇒ 冷门字段的正确用法是**当正交腿，不是当主腿**。
- 🔴 **先看 margin 量级，再看 alphaCount**。`analyst_revision_horizons` 1026 字段看着香，
  实测 margin **1.5~6.5bp**；`fit = sh × √(margin_bp × 0.0504)`，2.5bp 时 sh 2.0 也只有 fit 0.71
  ⇒ **数据集级薄 margin 天花板**。同 `finnews_nlp_scores`（2.4bp，fit 天花板 0.36）。
- 🔴 **ATOM（单数据集）的红线**：`cap/returns/close/volume/adv20/high/low/vwap` 属 `pv1`；
  `pv13_*_scibr/sector` 属 `pv13`。**混入即破坏 ATOM**。
  用 `pv13_1l_scibr` 分组的表达式**不是 ATOM**；要 ATOM 只能用豁免分组
  （country / exchange / market / sector / industry / subindustry）。
- 🔴 **`pv13_new_1l~6l_scibr` 整族封存**：分组字段 **cov 只有 0.373**（常规版 0.968），
  63% 样本没有分组值 ⇒ 换手 41~45% 全超 IND 0.40，sh 从 4.02 掉到 1.70/0.95。
  ⇒ 换手超限是**覆盖率结构缺陷**，不是层数/decay 参数问题。
- ⚠️ **静态字段索引会失真**：`_fields_366k_index.json` 里 GLB 的 `model264/other460/model219`
  标注可用，实测**全部 unknown variable**。选字段必须用 live API 或 `fields.sqlite` 复核。

---

## 3. PC 墙实测表（这些族已经撞死，别再花额度）

| 对象 | 实测 PC | 结论 |
|---|---|---|
| `fnd86_average_score`（IND 基本面） | 9 个变体 .8302~.8493；外层变换只动 0.002 | 已到顶 |
| `risk65` 整族 | 0.90 | 整族放弃 |
| `oth566` 系 | .74~.87 | 同 Category 换字段直接跳过 |
| `pv47_spret` | 0.72~0.78（S 3.69~3.98） | 字段级 PC 墙，换算子没用 |
| `model238`（IND） | 地板 .727 | 判死 |
| `other532` 族 | 地板 **.7307**（`1YNP7RYQ`） | 且该配置是唯一能过 2Y 的 ⇒ **参数层无解** |
| IND 主腿 `corr_vwap_with_volume` 单用 | .82~.86 | 必须挂正交腿 |
| `ai_equity_alpha`（2026-11-12） | .77~.82 | 靠 10% 豁免偶尔穿透，**不能当长期产线** |

**算子层旋转压 PC = 全废**：`ts_scale` / `ts_quantile` / `zscore` / `ts_rank` / `filter` /
`group_zscore` 逐一试过，量级 **0.002**。要压 PC 只能**跳字段层**或**加正交腿**。

**「加腿 = 正交化」是错的**：三区域腿 sh 3.24 但 PC **.7783**；两字段版 sh 2.82 **PC .7307**
⇒ **加腿把 PC 推高**。PC 由**语义身份**决定，不由腿数决定。

---

## 4. SC 与「腿组身份」（比 PC 更早更硬）

- **交一条，同腿组全废**。实测：提交 `O0AdpjwJ` 后，4 条候选 SC 从
  `0.6386 / 0.5610 / 0.6030 / 0.6982` 重算到 **`0.8942 / 0.8448 / 0.9141 / 0.7213`，4/4 FAIL**。
- 身份不是「主腿」，是「**腿组 + 框架**」。d34~d49 的 40+ 条共用同一组 4 条冷门腿
  （`LEGS4`），5 个字段里 4 个固定 ⇒ 换主腿只换 1/5，身份没变。
- ⚠️ **但「整组换腿」也是错的**（d50 证伪）：换掉 LEGS4 后 sh 腰斩（4.12 → 1.94），
  ROBUST 5/5 FAIL、LADDER 4/5 FAIL。`LEGS4` 不是标签，是**信号源 + 稳健性来源**。
- ⭐ **分组层数是 SC 一号杠杆**（d51，IND PV 结构）：

  | 分组 | sh | SC/PC | ROB | 门禁 |
  |---|---:|---:|---:|---|
  | 2l | 4.12 | ~0.87 | 1.03 | 提交后作废 |
  | **4l** | **4.02** | **0.6281** | 1.20 | ✅ 全 PASS |
  | 5l | 3.76 | **0.5443** | 1.02 | ✅ 全 PASS |
  | 6l | 3.62 | **0.5146** | 1.06 | ✅ 全 PASS |

  ⇒ **层数↑ ⇒ SC/PC 单调大降，sh 只掉 0.5**。IND 的 PV 结构从 **4l 起手，必探 5l/6l**。
  但**别拿 6l 提交**（网格端点，`gates.PARAM_SHAPE.reject_grid_max`），优选 4l（ROB 余量最厚）。
  ⇒ 算子/窗口/权重全是二阶：`ts_zscore` SC 0.8697、时序错配 0.8542、非等权 0.7181 全 FAIL。

- **工程落地**：跑批前先算「与已交 alpha 的字段重合」，重合 ≥3 别再花额度
  ⇒ 已固化成 `tools/leg_guard.py`。

---

## 5. 参数陷阱

- **候选 == 网格最大点 ⇒ 直接拒**（`gates.PARAM_SHAPE.reject_grid_max`）。
- **PC 邻域极差 ≥ 0.15 = 身份变更**：实测 decay 4→6 时 PC **0.385→0.690**，
  换档必须按**新假设**重走判别，不能当调参。
- **ROBUST 是权重天花板**：ROB 1.14 → w=1.0 时 .78 FAIL，斜率约 **−0.72/w** ⇒ w 最多约 0.65。
  靠加权重挤 PC 走不通。
- **4 周期 / 21+126 长端会卡 `LOW_2Y_SHARPE`**。
- `ts_mean` 平滑压换手甜点极窄（sm3 >> sm5 > sm7）。
- **低换手不降 Sharpe 线**：换手 7.2~7.5% 仍卡 1.58（旧「×0.85 折扣」说已作废）。
- 🔴 **正负控必然逐位镜像，这是算术恒等式，不是证据**（us35_a 反证，2026-11-12）。
  信号取负 ⇒ `w→−w` ⇒ `r→−r` ⇒ `Sharpe→−Sharpe` 精确成立；
  `fitness`（含 `abs(returns)`）与 `margin` 精确取负；换手（只看 `|w|`）**完全不变**。
  实测 us35_a c2 `+1.09 / .50 / .1892 / 4.2` vs c6 `−1.09 / −.50 / .1892 / −4.2`，
  而 1.09 + 4.2bp **是真信号**。
  ⇒ 判断信号强弱**只看 `|sh|` 与 `|margin|`**；"正负对称所以是噪声"这条推理链已废。
  （旧项目 `bl6mXVdm`「翻号救不回来」的**结论**仍对，但那是因为原方向本身就坏。）

---

## 6. 工程 / API

- **并发上限 3~4**，`429 = 账号级并发槽满，不是额度`。`401/403` 才是永久失败。
  **只能单 worker**；双 worker 会复活僵尸 RUNNING + HTTP 500。
- **`POST /simulations` 数组形态（≥2 条）只认第一条的 settings**，整批共享 decay/中性化。
  要逐条改 settings 必须**逐条 POST**（`tools/run.py` 就是这么做的）。
- **网页端的 Single / Multi / Super / Region-Agnostic 是「仿真类型」，不是并发开关**，
  不提高同时运行数。
- **`ts_median` 不存在**（11-10 核），官方模板里见到就用 `ts_mean` 改写。
- **`/alphas/{id}` 的 `is.checks` 会滞后显示 PENDING**，与 `/check` 不一致时**以 `/check` 为准**，
  且必须看 PASS 的 **value**，不能只看 result。
- **`vec_avg(MATRIX)` 静默 FAIL**（无 message、无 alpha）——详见 `type_matrix.md`。

---

## 7. 2026-11-16 新增（一阶/二阶/三阶 + 官方管线）

> 来源：官方 `machine_lib.py`（`first_order_factory` / `get_group_second_order_factory` /
> `group_factory` / `trade_when_factory`）与 2026-11-16 的实测。

### 7.1 算子要按「存量 / 流量」选，不能默认差分
| 字段族 | 水平 `group_rank(F)` | 变化 `group_rank(ts_delta(F,5))` |
|---|---:|---:|
| risk70 风险因子（存量） | **1.21~1.25** | **0.08** |
| stock_search_trends 热度比（存量） | **1.99** | ~0 |
| ai_equity 模型分（流量型打分） | ~0.2 | **2.64** |

⇒ 对存量字段套 `ts_delta` 等于把信号毁掉。**风险因子、热度、情绪、持仓类都属存量。**

### 7.2 官方预处理有实测增益

`winsorize(ts_backfill(F,120), std=4)` 逐条腿包上：

| 版本 | Sharpe |
|---|---:|
| 不包 | 2.51 |
| 包上 | 2.54 |
| 包上 + 二阶换市值桶分组 | **2.64** |

### 7.3 三阶 `trade_when` 改不了 PC

| 版本 | Sharpe | 换手 | PC |
|---|---:|---:|---:|
| 无条件持仓 | 2.13 | 29.3% | **0.8293** |
| 放量期才持仓 | 2.15 | 8.5% | **0.8091** |

⇒ **PC 是信号本身的性质，不是结构的性质。** 分组、条件化、参数都碰不到它。
三阶只影响换手与 fitness（0.90 → 1.57），且容易把换手压出主题带。

### 7.4 冷门字段 ≠ 低 PC（重要）

`stock_search_trends` 只有 **6 人使用**，但 PC = **0.83**。
`risk70` 的风险因子使用人数 50~138，PC = **0.85**。

⇒ **PC 看的是经济机制，不是字段稀有度。** 追「没人用的字段」来降 PC 是错的方向。
真正决定 PC 的是：这个机制在生产池里有没有被大规模挖过。

### 7.5 单数据集 atom 的天花板（risk70 实测）

6 腿加权 + 官方预处理 + 市值桶分组：

```
Sharpe 2.64 / Fitness 1.86 / 换手 23.27% / SUBU 1.71 / ladder 3.80 / SC 0.6317
PC 0.8477 ❌ 且平台 operatorCount = 50
```

⇒ 风险模型因子是**强度富矿、独特性废墟**：能做出 2.6 的 Sharpe，但过不了 PC，六维代价也高。

### 7.6 ETF 净申赎（被动资金流）：信号真、margin 薄（2026-11-16，26 条）

`other580`（55 个 MATRIX 字段 / u=0~5）构造「净流入 = positive_count − negative_count」：

| 构造 | Sharpe | Fitness | 推算 margin |
|---|---:|---:|---:|
| sqrt/log 加权 · 市值桶 | **1.17** | 0.52 | ~3.9bp |
| 5/20/60 日合成 | 1.17 | 0.55 | ~4bp |
| 净额改占比（归一化） | 0.93 | 0.35 | — |

- **20 种构造普遍落在 1.0~1.17** ⇒ 信号是真的，不是噪声
- 但 fitness 只有 0.5 ⇒ margin 约 3.9bp，**低于 5bp 的商业下限**
- 归一化（占比）反而更差 ⇒ 笔数「净差」比「占比」信息量大
- 卡在：**信号广度够、强度不够、成本太重**。复活条件：只在流极端时持仓（提高 margin）

### 7.7 频率错配：年度/季度报表数据集进不了 15~30% 主题带（2026-11-16）

`fundamental72`（标准财报）/ `fundamental93`（递延税·应计比率）实测：

| 项 | 值 |
|---|---|
| 应计因子最高 Sharpe | **0.61**（A 库）/ **0.59**（B 库） |
| 换手 | **1.44%**（主题要求 15~30%） |

- **年度数据的换手天然只有 1~2%**，与该主题的 15~30% 是**频率层面的结构性冲突**
- 强行用 `ts_delta` 提换手 ⇒ 按 §1 会把信号毁掉（`ts_rank`/差分对慢变量是毒药）
- ⇒ **做换手主题时，先用「数据更新频率」筛数据集**：
  日频（量价/期权/新闻/内部人/社交）才有资格；年报/季报口径直接排除，省下整轮模拟

### 7.8 字段筛选的甜点区：**新上架 + alpha 数中间**（2026-11-16 实测 + 用户经验）

**反直觉实测**：使用人数（users）是**正面**指标，不是负面。

| risk70 字段档 | 使用人数 | 最高 \|Sharpe\| |
|---|---:|---:|
| A 极冷门 | ≤2（41 个字段） | **0.57** |
| B 冷门 | 3~10（59 个） | 同样弱 |
| D 拥挤 | 222 / 795 | **1.21 ~ 1.25**（6 腿合成 2.64） |

⇒ **u=0 往往不是蓝海，而是"根本没信号"**（41 个 u≤2 字段里无一 ≥0.8）。
⇒ **alphaCount 上百** 才是红海（拥挤、PC 高）。

**甜点区 = 新上架 × alpha 数中间**：

```
dateCreated 在最近 6~12 个月内   ← 生产池还没来得及消化，PC 天然低
alphaCount 约 1 ~ 20            ← 有人验证过能用，但没到烂大街
```
使用方法（`field_meta` 已带这两列）：

```sql
SELECT dataset, field, users, alphas, created
FROM field_meta
WHERE region='USA' AND type='MATRIX' AND sec_cov>=0.95
  AND created >= '2025-06-01'
  AND alphas BETWEEN 1 AND 20
ORDER BY created DESC, alphas ASC
```

> 对照：`stock_search_trends`（2026-03 上架 / 6 人用）确实做出了 Sharpe 1.99~2.30，
> 但 **PC 0.83~0.90** ⇒ 说明"新"本身不足以保证独特，只是必要条件之一；
> 最终仍要靠 **PPAC 通道（看 PPC 不看 PC）**才能出货。

### 7.9 主题有三层，只有一层能用于 PP 提交（2026-11-16 实测，**含一次自我纠错**）

提交页会同时给出三类匹配，**它们互不替代**：

| 层 | 例子 | 作用 | 能否用于 Pure PP |
|---|---|---|---|
| **Pyramid Theme** | `USA/D1/OTHER Pyramid Theme` ×1.4 | 影响金字塔倍数 | ❌ |
| **普通 Theme（turnover）** | `USA/D1 turnover 15...30% Theme` ×2.0 | 影响主题倍数 | ❌ **不是 PP 主题** |
| **Power Pool Theme** | `GLB/D1 Power Pool Nov'26` ×1.0 | **Pure PP 提交的唯一准入条件** | ✅ |

实测证据：
- `6XMYKY05`（USA，Sharpe 2.25，换手 27.36%）→ `MATCHES_THEMES` **PASS**（含 turnover 主题 ×2.0 + Pyramid ×1.4，合计 3.14），
  但提交页仍是 **`1 FAIL — Pure Power Pool submission does not match any Power Pool Theme`**
- ⇒ **"主题倍数命中" ≠ "PP 资格"**。我曾把这两件事混为一谈，是错的。
- **USA 区本月没有 Power Pool 主题**（只有 GLB/D1、OTHER/D1 Sept），所以 **USA 侧本月无法走 PPAC**。

PP 主题自身的准入条件尚未确定：GLB 的 `g8`（换手 51.15%）与 decay 4 版（换手 38.51%）均为
`MATCHES_THEMES` WARNING ⇒ **PP 主题不是简单地看换手区间**，判据待查（页面口径优先）。

### 7.10 通道选择决定能不能交（同日）

同一条 alpha：

| 通道 | 关键项 | 结论 |
|---|---|---|
| REGULAR | `PROD_CORRELATION` 0.8756 | ❌ FAIL |
| **PPAC** | `POWER_POOL_CORRELATION` **0.3755** | ✅ **PASS** |

⇒ **PC 高的 alpha 未必不能交，换 PPAC 通道即可**（PPAC 豁免 PC/Fitness/Ladder，只要 Sharpe>1 + PPC<0.5 + 主题命中 + ≤3 字段/≤8 算子 + 风险中性化）。

### 7.11 GLB 侧首轮（同日夜）：风险暴露弱，日历概率强

`risk70` 的 GLB 版本（行业/国家暴露）：Sharpe **-0.41 ~ 0.87**，全部不过 1.0。
`global_seasonal_model` 的日历概率：`pv_12m_5d_q5_label4_probability`
- · sector 分组 → **1.35**
- · country 分组 → **1.06**

⇒ GLB 要用「日历/状态」类字段，不要用「风险暴露」类。

---

## 8. 2026-11-16 点塔实测（六塔全败，结构性问题）

### 8.1 已点亮 / 未点亮（用户 live 截图 + API 核准）

| 已点亮 | 条数 | | 未点亮（12 个） |
|---|---:|---|---|
| Model | 15 | | Broker · Earnings · Fundamental · Imbalance |
| Price Volume | 6 | | Insiders · Institutions · Macro · Option |
| Other | 4 | | Risk · Sentiment · Short Interest · Social Media |
| Analyst | 3 | | |
| News | 1 | | |

> `pyramid_theme.md §1` 的 11-09 快照（Other 4 / Analyst 3 / PV 4 / Model 13）已过期，
> 以用户 11-16 live 截图为准。

### 8.2 点塔骨架：文档写的和实测的不一致

`pyramid_theme.md §4` 写「进塔条骨架统一 `rank(ts_decay_linear(F,20))`，sh 1.03~2.40」。
按这个骨架 + `winsorize(ts_backfill(F,120),std=4)` 实测（us237_a / us238_a）：

| 塔 | 数据集 | 最好 sh | 换手 |
|---|---|---:|---:|
| Option | option40 | 0.22 | 0.83% |
| ShortInterest | shortinterest29 | 0.52 | 1.14% |

⇒ **骨架没错，是这些数据集本身没有 D1 信号**。`ts_decay_linear(F,20)` 在低频数据上
换手被压到 0.8~4%，连主题带（15~30%）都进不去。

### 8.3 六塔两轮全败总表（us232_a / us233_a / us237_a / us238_a，共 22 条）

| 塔 | 数据集 | 最好 sh | 最好换手 | 卡点 |
|---|---|---:|---:|---|
| Option ×1.1 | option40（208 字段，多期限）| 0.43 | 19.4% | 期限比无信号 |
| ShortInterest ×1.1 | shortinterest29 | 0.56 | 8.4% | 月度数据太慢 |
| Fundamental ×1.1 | fundamental23 | **1.03** | 1.37% | 换手太低 + PPC 0.5661 |
| Risk ×1.1 | risk70 行业暴露度 | 0.53 | 0.69% | 慢变量 |
| Sentiment ×1.1 | twitter_sentiment_l2 | 0.09 | 32.8% | 情绪无增量 |
| SocialMedia ×1.1 | twitter_sentiment_l2 | -0.60 | 17.5% | 反向也只有 0.60 |
| PV ×1.1 | pv98 interval_* | 0.96 | 62.8% | sh 不够且换手爆 |
| Analyst ×1.2（已点）| analyst10 | 0.15 | 13.4% | 字段太弱 |

### 8.4 🔴 结构性结论：点塔与「ATOM + 不加加减减」互斥

四条约束同时成立时，六塔里**没有一塔能出 sh ≥1.0**：

1. 单数据集（ATOM）
2. 表达式不加加减减（用户 11-16 新要求）
3. sh ≥ 1.0（PP 门槛）
4. 换手 15~30%（Qy2rjZy 主题）

**唯一同时满足的是 `stock_search_trends`（Other 塔，已点亮 4 条）** ——
它的「短窗/长窗比值」结构本身自带信号，是特例而非通例。

⇒ 要点塔必须**放开至少一条**：
- 放开 ATOM（多数据集 3 字段内）→ 可做 risk70 三腿等
- 或放开「不加加减减」→ 可做多腿加权
- 或接受 sh <1.0 走不了 PP 通道

### 8.5 另两条今日修正

- **`MATCHES_PYRAMID` 与 `MATCHES_THEMES` 是两套独立判定**：
  塔归属看数据 `category`（自动），PP 主题看换手 15~30%。
  实测 `1YWnzp9M` 换手 1.37% 仍 `MATCHES_PYRAMID PASS: USA/D1/FUNDAMENTAL ×1.1, effective=1`。
- **`rK7kqklj` 的 `pyramidThemes.effective = 0`**：多数据集混合不属于任何单一塔。
  单数据集才会记入塔。

---

## 8b. 2026-11-16 晚：大批量网格的两条硬结论

### 8b.1 算子 × 字段族的量化对照（drill1，80 条实测）

同一批字段，只换一阶算子，结论完全相反：

| 数据集 | 字段类型 | ts_rank22 | ts_rank66 | ts_zscore250 | level |
|---|---|---:|---:|---:|---:|
| `chart_model_alpha` | 期权 ATM 波动率 | **1.94**（4/6 过线） | 1.91 | 1.38 | **0.09** |
| `model26` | 分析师估计计数 | 1.43 | 1.24 | 0.70 | **1.91** |

⇒ **同一个 `ts_rank`，一个族从 0.09 跳到 1.94；同一个 `level`，另一个族从 1.20 跳到 1.91。**
⇒ 判定顺序：
1. 比率 / 计数 / 离散量 → `level`
2. 价格 / 波动率 / 连续幅度 → `ts_rank`
3. 变化率 / 差分型 → `ts_delta`
4. 不确定 → 先跑「4 算子探针」（4 条模拟）标定，再展开

### 8b.2 fitness 才是主筛子（big1，320 条）

| 门槛 | 条数 | 占比 |
|---|---:|---:|
| Sharpe ≥ 1.58 | 27 | 8.4% |
| **Sharpe≥1.58 且 Fitness≥1.0** | **5** | **1.6%** |

⇒ 27 条里有 22 条被 fitness 淘汰（margin 薄）。只看 Sharpe 会得到 5 倍虚高的工作量。
⇒ **1.6% 过线率意味着：要 5 条候选得跑 300 条，要 50 条得跑 3000 条** —— 5000/天吞吐是必需。

---

## 9. 2026-11-18：算子多样性与跨区一致性

### 9.1 账户的算子使用极度单一（六维病根）

抽样 200 条表达式统计（可用 84 个 REGULAR 算子）：

`
group_rank 198 · ts_delta 127 · reverse 112 · ts_mean 89
ts_backfill 68 · winsorize 68 · power 60 · rank 60 · ts_zscore 17
`

**只用了 9 个，75 个从未用过。** 这不是「算子数少」，是「形状单一」——
所有 alpha 都是 group_rank(ts_xxx(F), subindustry) 的变体。

### 9.2 换算子能同时提升质量与多样性（实测）

在已验证字段 dl_riskfree_returns.quantile_label_1bucket_5day_ohlcv_2（EUR）上，
逐条替换算子，结果：

| 算子组合 | Sharpe | Fitness | 换手 |
|---|---:|---:|---:|
| signed_power + zscore | **3.26** | **1.76** | 17.3% |
| 
ormalize + 	s_decay_linear | **2.86** | **1.82** | 11.7% |
| group_neutralize + 	s_rank | 2.15 | 0.81 | 21.6% |
| group_zscore + 	s_av_diff | 1.82 | 0.57 | 28.1% |
| 	s_regression | 1.13 | 0.21 | 53.8% |
| 	s_ir | 0.78 | 0.33 | 16.1% |
| 	s_av_diff + group_rank | 2.44 | 0.99 | 21.8% |
| 	s_quantile | 1.78 | 0.53 | 28.7% |

⇒ **只用了 2~4 个算子，换手 11~17%，Sharpe 到 3.26**。
说明「少而不同」优于「多而重复」。

**已确认可用的新算子（11 个）**：
signed_power、zscore、
ormalize、	s_decay_linear、group_neutralize、
	s_rank、group_zscore、	s_av_diff、	s_regression、	s_ir、	s_quantile

**仍在报错、待调试（6 个）**：
ector_neut、	rade_when、	s_arg_max、kth_element、hump、	s_target_tvr_decay

### 9.3 跨区一致性（RA 的硬前提）

用「USA/EUR/ASI 三区 alphas 都 ≥5」筛出 85 个硬证据字段，跑 EUR + ASI 同形状后，
**7 条 CONSISTENT+（两区同为正且都 ≥1.0）**：

| 字段 / 形状 | EUR | ASI |
|---|---:|---:|
| dl_riskfree.quantile_label_1bucket_5day_ohlcv_2 · level | 3.07 | 6.00 |
| dl_riskfree.quantile_label_1bucket_20day_ohlcv · level | 2.85 | 5.88 |
| dl_riskfree.probability_label2_3quantile_5day_ohlcv · level | 2.27 | 5.53 |
| dl_riskfree.probability_label0_2quantile_20day_ohlcv · z60 | 1.99 | 5.13 |
| global_seasonal_model.confidence_bucket4_pricevol_calendar_5d · level | 3.17 | 4.06 |
| pv47_for_statssimple_only_spret · z60 | 3.33 | 4.35 |

**反例（同一个字段换形状会翻符号）**：
pv47_for_statssimple_only_spret 在 level 下 EUR **−3.76**（USA +2.87），
只有 z60 形状才一致 ⇒ **不能拿 level 的结论推 z60**。

## 10. 2026-11-19：PC 的地区差异是决定性的

今天在四个地区各测了多组 alpha 的 PC，结论：

| 地区 | PC 实测范围 | 结论 |
|---|---|---|
| USA | 0.66 ~ 0.87 | 偶有 0.66~0.69 可过 |
| EUR | 0.70 ~ 0.85 | 难过 |
| ASI | 0.76 ~ 0.83 | 难过（Sharpe 6.03 也过不了） |
| **GLB** | **0.25** | ✅ **唯一低 PC 地区** |

**原因**：PC 是与该地区生产池的相关性；GLB 生产池薄 ⇒ PC 天然低。
这与「Power Pool 只在 GLB」完全吻合。

**战略含义**：
1. 想在 USA/EUR/ASI 提交，PC 是主要瓶颈，通过率约 5%。
2. **GLB 是唯一能稳定过 PC 的地方**，且必须用 PP 主题推荐的 33 个数据集
   （否则 MATCHES_THEMES 不命中，如 RAdzZXQ 用 risk70）。
3. GLB 慢（每条占 2 槽），但配额是纯 PP 每天 1 条 + 每月每范围 10 条。

### 10.1 今日量化结果（analyst_consensus 全族 1,824 条）

| 环节 | 数量 | 通过率 |
|---|---:|---:|
| 回测 | 1,824 | — |
| Sharpe≥1.58 且 Fitness≥1 | 204 | 11% |
| + SUbU / 2Y 过关 | 82 | 4.5% |
| + SC 过关 | 16 | 0.9% |
| **+ PC 过关** | **1**（zqdY0Wjo） | **0.05%** |

⇒ **PC 是唯一真正的瓶颈**，其余环节都能过。

---

## 11. QUICK 的 Sharpe 不能用来判「过没过 1.2」（2026-11-20 三组实测）

同一个字段、同一条表达式，只改 `simulationMode`（QUICK ↔ FULL）：

| 字段 / 形态 | QUICK | FULL | 差（QUICK−FULL） |
|---|---:|---:|---:|
| `lowest_price_dlr1` · `ts_rank22` | −1.22 | +0.91 | 0.31 |
| `region_company_size_percentile_rank` · `ts_delta5` | 1.06 | 0.80 | 0.26 |
| `actual_value_eps_annual12` · `ts_delta1` | 1.94 | 2.14 | **−0.20** |

**结论**：差值不稳定（+0.26 / +0.31 / −0.20），**不存在「QUICK 减 0.3 等于 FULL」的换算**。

**执行规则**：
1. QUICK 只用来判**方向**（正/负）和**换手量级**，不用来判过线。
2. 任何要写进「候选」「种子」「差一项」的结论，指标必须来自 FULL。
3. 一阶快筛（QUICK）出线后，第一条 FULL 是必须的确认作业，不能省。
4. 一阶入围线 1.2 / 0.7 若用 QUICK 判，建议临时抬到 1.5 / 0.9 再筛，减少 FULL 白跑——
   但这只是省钱的启发式，**不是等效换算**。

**反向证据要留着**：`actual_value_eps_annual12` 在 FULL 上反而更高（1.94→2.14），
说明 QUICK 的偏差方向本身依赖字段，不能套统一系数。

## 12. 2026-11-21：隔夜 1,345 条的复核 —— 初判「0 条可用」是错的

隔夜 `alpha_machine` 跑了 **97 个批次 / 1,345 条结果**（1,320 条有效），
按 Sharpe≥1.2 且 Fitness≥0.7 得到 35 行、**去重后 21 个唯一 alpha**。
初判「21 个种子 0 条可用」，复核后 **至少 1 条（`akaKa6Pw`）是真候选**。

### 初判的三个错误（必须记住，都是口径问题）

| 错误 | 初判说法 | 实测 |
|---|---|---|
| **margin 单位** | `RReEvJ9e` margin 0.0045bp，「比正常 5~30bp 差 1000 倍」 | `is.margin=0.004542` 是**小数**，= **45.42 bp**，优于正常上限 |
| **用 QUICK 判强度** | 21 条种子判真假 | 33/35 是 QUICK。`RReEvJ9e`(QUICK) 2Y=0.0 FAIL vs `akaKa6Pw`(FULL) 2Y=1.73 PASS |
| **2Y 的因果** | 「2Y=0 说明字段近两年停更」 | 回测区间 2014-01-01~2023-12-31，**不含 2024 后**，2Y=2022~2023。真因是持仓 313/20 极度集中 |

### 仍然成立的两条

1. **高换手真实**：`3q00qGAe` 82.5%、`LLKMoGW9` 84.3%、`E5Q6n8K1` 86.0%，一批 55~86% 全在 15~30% 带外。
2. **多空失衡真实**：`RReEvJ9e` 多 313 / 空 20，CONCENTRATED_WEIGHT FAIL（value 0.5 / limit 0.1）。

### 唯一真候选 `akaKa6Pw`（FULL）

`risk62.rsk62_return`，`group_rank(-(rank(winsorize(ts_backfill(rsk62_return,120),std=4))),industry)`

Sh 1.69 PASS ｜ 2Y 1.73 PASS ｜ 集中度 PASS(1618:1512) ｜ 子宇宙 1.42 PASS ｜ margin 4.74bp ｜ 换手 55.4% PASS
只缺 **LOW_FITNESS 0.82**（<1.0）与 **CLUSTER_TEST 1.56**（<1.58）。
字段跨区可用：USA a=15 / EUR a=776 / AMR a=468，覆盖率均 1.0 ⇒ 可做 ARC。

### margin 的单位（最容易错的一条）

BRAIN 的 `is.margin` 是**小数**，**1 bp = 0.0001**，面板显示时 ×10000。
本地 344 条实测：p50 = 8.4e-05（0.84bp）、p90 = 0.002142（21.4bp）、max = 0.006028（60bp）。
⇒ 判 margin 必须写 `margin < 1e-4`；写 `margin < 1.0` 等于要求每笔 100% 利润，**任何 alpha 都过不了**。

### 硬闸（`tools/wave.py::_hard_gate`）

```
LOW_2Y_SHARPE           必须 PASS
CONCENTRATED_WEIGHT     必须 PASS（多空比 0.34~3.0）
LOW_SUB_UNIVERSE_SHARPE / IS_LADDER_SHARPE  必须 PASS
turnover                <= 70%
margin                  >= 1e-4（1 bp）
```

**注意**：这道闸只在 `wave.py` 里；`alpha_machine.py` 尚未调用它，昨夜那批没走闸。

**一句话**：种子判据只写 Sharpe/Fitness 会放进伪影，但把 margin 单位读错会把真货一起杀掉。
两个照妖镜（2Y、margin）都对，前提是**单位对、模式对（FULL）**。

---

## L13 高 Sharpe 反而过不了 Robust —— 「自证一致」陷阱（2026-11-27 实测，R20261127_002）

**现象**：12 条 ASI `dl_riskfree_returns` 纯 level rank 候选，Sharpe 4.0~5.0，全部只挂
`LOW_ROBUST_UNIVERSE_SHARPE.WITH_RATIO` + `LOW_ROBUST_UNIVERSE_RETURNS`，达成率整齐地卡在 84~89%。
门槛是 **alpha 自身 Sharpe 的 90%**（P34），所以 Sharpe 5.00 时门槛是绝对线 4.50，而 Robust 子池
（更流动 / 更大市值）只能复现全池收益的 **84%** ⇒ **Sharpe 越高，越难自证**。

**10 条修法实测，全部失败**：

| 试什么 | 结果 |
|---|---|
| `ts_zscore(...,60)` 时序化（仿 `blad9WlM`） | 达成率 **85.2% → 76.0%**，更差。`blad9WlM` 能过是字段差异，不是形状差异 |
| 内层 `group_zscore(...,country)` | 85.2% → 86.6%，方向对但只 +1.4pp，不够 |
| `STATISTICAL` → `MARKET` | Robust Sharpe 过（97.7%），但 **Sharpe 5.00 → 2.22 腰斩**，Robust returns 仍差 2.7% |
| `truncation` 0.08 → 0.05 | **零效果**，读数逐位相同 |

**为什么 trunc 没用**：持仓 3500+ 只时单票权重远低于 5%，截断根本不触发。
⇒ 截断只在「持仓少 / 权重集中」的 alpha 上才有意义，别对宽基 alpha 调 trunc。

**结论**：`dl_riskfree_returns` 纯 level rank + STATISTICAL + Sharpe 4~5 这条路判死，不再扫参。
**推广**：以后看到「所有候选都整齐地差 5~6 个点、而且 Sharpe 都在 4 以上」，先怀疑 90% 自证陷阱，
不要逐条换字段重跑 —— 换字段救不了，只能把 Sharpe 主动降下来（但降 Sharpe 往往连带把收益也降掉）。

---

## L14 GLB 三区门禁：覆盖率不齐是根因，`filter=true` 救不了场（2026-11-27 实测，R20261127_001）

课程原式（跨库三腿）GLB 跑出 Sharpe 1.91 / Fitness 1.30，但 **EMEA 分区 Sharpe 0.60 FAIL**。
把第三条腿 `analyst_book_value_revision_ntm_1m`（`model109`，覆盖率 **0.741**，美股训练）
换成同库 `single_bucket_5day_return_estimate_ohlcv_img`（覆盖率 **0.956**）后：

| | 三腿覆盖率 | Sharpe | EMEA |
|---|---|---:|---:|
| 原式（跨库） | 0.956 / 0.956 / **0.741** | 1.91 | **0.60 FAIL** |
| 单库 | 0.956 / 0.956 / **0.956** | **3.22** | **1.73 PASS** |
| 单库 + `filter=true` | 同上 | 3.23 | 1.73 PASS |

**机制**：`add(x,y)` 默认 `filter=false` ⇒ 任一腿 NaN 整条不持仓 ⇒ 最弱那条腿缺数据的区域
（这里是 EMEA）几乎零持仓 ⇒ 分区 Sharpe 归零。**单库化不是「掉分」，是把最弱腿拉到同一覆盖率，+69%。**

**关键否定**：`filter=true` 只 +0.01、持仓数几乎不变（4579+4344 vs 4578+4335）。
覆盖率**不齐**时它未必救得了，覆盖率**齐了**以后它无事可做。
⇒ 治覆盖率不齐，正确手段是**换同库同覆盖率的腿**，不是加 `filter=true`。

**附带（待核）**：GLB 分区检查同一项会判不同等级 —— 0.60/0.48 判 FAIL，0.89/0.99 判 WARNING。
样本仅 5 个读数，不写成规则；遇到 0.8~1.0 的分区读数先看 `result` 原文再判。
