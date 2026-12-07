# 平台基础手册（WorldQuant BRAIN）

> 本文件是**可查手册**，不是结论文件。结论类的东西写 `COLLAB.md`。
> 所有取值都是 2026-11-18 用 `OPTIONS /simulations`、`GET /operators`、
> `GET /data-fields` 和本地 `foundation/fields.sqlite` 现拉的，不是记忆。
> 标注 **[实测]** 的条目在本账号上验证过；标 **[推断]** 的请自行复核。

---

## 1. 三种 Alpha 类型

| 类型 | `type` 值 | 表达式字段 | 说明 |
|---|---|---|---|
| 普通 Alpha | `REGULAR` | `regular` | 一条表达式，单地区单 universe |
| 超级 Alpha | `SUPER` | `selection` + `combo` | 从已有 alpha 池里选一批再组合，**不写表达式** |
| 跨地区 Alpha | `REGION_AGNOSTIC` | `regular` | 一条表达式跑遍所有地区，自动生成 child（RA） |

**[实测] 三种类型的硬约束**

- `REGULAR`：`region` 任意，`universe` 按地区取（见 §2）。
- `SUPER`：必须有 `selection`（筛选表达式）+ `combo`（权重表达式）+ `selectionHandling` + `selectionLimit`。
  `selection` 里**不能用 `fitness`**（报 `unknown variable "fitness"`），`prod_correlation` 可以用。
  `combo` 里 `generate_stats(alpha).returns` 的点号写法不被接受，要先 `stats = generate_stats(alpha);`。
- `REGION_AGNOSTIC`：`region` 必须是 `ALL`，`universe` 只能 `LARGE/MEDIUM/SMALL`，`delay` 只能 `1`。
  **必须单条 POST，不能放数组**，否则整批静默 `CANCELLED`。
  平台按字段的地区覆盖自动生成 child（上限 4：USA/EUR/ASI/GLB），闸门是「至少 2 个 child 可提交」。

---

## 2. 地区与参数（`OPTIONS /simulations` 现拉）

### 2.1 13 个地区

`ALL` `USA` `GLB` `EUR` `ASI` `CHN` `KOR` `HKG` `AMR` `IND` `DEU` `GBR`

`ALL` 只用于 `REGION_AGNOSTIC`，不能用于 `REGULAR`。

### 2.2 每个地区的 universe / delay

| 地区 | universe 可选 | delay |
|---|---|---|
| **ALL** | `LARGE` `MEDIUM` `SMALL` | 1 |
| **USA** | `TOP3000` `TOP2000` `TOP1000` `TOP500` `TOP200` `TOPSP500` | 1, 0 |
| **GLB** | `TOP3000` `MINVOL1M` `MINVOL10M` `TOPDIV3000` | 1 |
| **EUR** | `TOP2500` `TOP1200` `TOP800` `TOP400` `TOPCS1600` | 1, 0 |
| **ASI** | `MINVOL1M` `MINVOL10M` `TOP500` | 1 |
| **CHN** | `TOP2000U` | 0, 1 |
| **KOR** | `TOP600` | 1 |
| **HKG** | `TOP800` `TOP500` | 1 |
| **AMR** | `TOP600` | 1, 0 |
| **IND** | `TOP500` | 1 |
| **DEU** | `TOP500` | 1, 0 |
| **GBR** | `TOP700` | 1, 0 |

**[实测] RA 的 universe 映射**：`LARGE` → USA `TOP3000` / EUR `TOP2500` / ASI `MINVOL1M` / **GLB `MINVOL1M`**（不是 TOPDIV3000）。

### 2.3 neutralization（12 种，USA/GLB/EUR/ASI/KOR/HKG/IND/DEU/GBR 全有）

| 值 | 含义 |
|---|---|
| `NONE` | 不中性化 |
| `MARKET` | 去市场 beta |
| `SECTOR` | 去行业板块 |
| `INDUSTRY` | 去行业 |
| `SUBINDUSTRY` | 去细分行业 |
| `STATISTICAL` | 统计风险模型（多因子） |
| `CROWDING` | 去拥挤因子 |
| `FAST` / `SLOW` / `SLOW_AND_FAST` | 去快/慢/快慢因子 |
| `REVERSION_AND_MOMENTUM`（RAM） | 去反转与动量 |
| `COUNTRY` | 去国家（仅 GLB/EUR/ASI/AMR） |

**这是被严重低估的杠杆 [实测]**：同一表达式同一字段，只换 neutralization
（`mean_estimate_eps_annual12_3`，USA/TOP3000/D1/decay 8）：

| neutralization | Sharpe | Fitness | 换手 | margin |
|---|---|---|---|---|
| STATISTICAL | 1.39 | 0.55 | 24.5% | 3.1bp |
| SUBINDUSTRY | 1.51 | 0.74 | 24.6% | 4.8bp |
| **INDUSTRY** | **1.59** | **0.85** | 24.0% | **5.8bp** |

### 2.4 其他 settings

| 字段 | 合法值 | 备注 |
|---|---|---|
| `instrumentType` | `EQUITY` | 只有股票 |
| `decay` | 整数，通常 0~512 | **自由参数**，压换手最有效的旋钮 |
| `truncation` | 0.01~0.5，常用 0.08 | 单票权重上限 |
| `pasteurization` | `ON` / `OFF` | 一般 ON |
| `unitHandling` | `VERIFY` | 只有这一个值 |
| `nanHandling` | `ON` / `OFF` | 一般 ON |
| `maxTrade` | `ON` / `OFF` | **[实测] 地区差异极大**：GLB 上 OFF 让 fitness 0.74→1.03；USA 上 OFF 反而伤（fit 1.14→0.91） |
| `maxPosition` | `ON` / `OFF` | 一般 OFF |
| `language` | `FASTEXPR` / `PYTHON` | |
| `simulationMode` | `FULL` / `QUICK` | QUICK 快但精度低 |
| `testPeriod` | 字符串，如 `P0Y0M0D` | 留出的测试期，默认不留 |
| `componentActivation` | `IS` / `OS` | 组件激活区间 |
| `selectionHandling` | `POSITIVE` / `NON_ZERO` / `NON_NAN` | 仅 SUPER |
| `selectionLimit` | 整数，通常 ≥10 | 仅 SUPER |

---

## 3. 字段怎么查（4 条路）

### 3.1 在线 API（要什么查什么）

```python
GET /data-fields?instrumentType=EQUITY&region=USA&delay=1&universe=TOP3000
    &dataset.id=<ds>&search=<关键词>&limit=50
```

**注意 [实测]**：`limit` 最大 50，且 `offset + limit ≤ 100`，超了报
`pagination limit too high` / `maximum offset + limit for search query is 100`。
所以查大库要按 `dataset.id` 或 `search` 缩小范围，不能靠翻页。

返回里每个字段的关键属性：

| 属性 | 含义 | 怎么用 |
|---|---|---|
| `id` | 字段名，表达式里直接用 | — |
| `type` | `MATRIX` / `VECTOR` / `GROUP` | **VECTOR 必须先 `vec_avg/vec_sum/...` 解包**，不能 `ts_backfill(VECTOR)` |
| `coverage` | 覆盖率 0~1 | 低于 0.8 基本别碰，低于 0.5 直接弃 |
| `userCount` | 多少人在用 | 0 = 没人碰过 ⇒ PC 低的机会 |
| `alphaCount` | 这个字段进过多少 alpha | **0 = alphas=0 ⇒ 模拟免费 + 未使用字段加成** |
| `dataset.id` | 所属数据集 | 单数据集是拿 3X 乘数的前提 |
| `description` | 官方描述 | **必读**。很多坑写在里面（例：`exercise_price` 是「行权价」，所以它是股价代理） |
| `themes` | 命中的主题 | 空 = 不参与主题乘数 |

### 3.2 本地库（快，能联表）

`foundation/fields.sqlite`，表 `fields`，列：
`region, field, type, cat, ds, cov, users, alphas, pm`

```sql
-- 找 USA 免费且没人用过的字段
select field, ds, cat, type, cov from fields
where region='USA' and alphas=0 and cov>=0.85 order by cov desc limit 50;

-- 找跨区共享字段（组 RA 的前提）
select a.field, a.ds from fields a join fields b on a.field=b.field
where a.region='USA' and b.region='GLB' and a.alphas=0 and a.cov>=0.85;

-- 按塔类清点
select cat, count(*), count(distinct ds) from fields
where region='USA' group by cat order by 2 desc;
```

**坑 [实测]**：非 ASCII 路径下 SQLite 开 `mode=ro` URI 会报 `unable to open database file`；
必须 `sqlite3.connect(str(路径))` + `PRAGMA temp_store=MEMORY`（`count(distinct ...)` 要临时表）。

### 3.3 本项目自带的查询器

```bash
./py.cmd tools/query.py fields --region USA --ds analyst10 --limit 300
./py.cmd tools/query.py fields --region USA --ds analyst10 | awk 'NR>1 && $4>=0.85'
```

### 3.4 算子清单

```python
GET /operators        # 本账号 103 个
```

按类别：`Time Series` 30 · `Arithmetic` 16 · `Reduce` 14 · `Logical` 11 · `Group` 11 ·
`Cross Sectional` 7 · `Vector` 7 · `Transformational` 4 · `Special` 3

每个算子有 `scope`，决定它能用在哪种 alpha 里：

- `['COMBO','REGULAR']` 59 个 —— 普通 alpha 和 SUPER 的 combo 都能用
- `['COMBO','REGULAR','SELECTION']` 25 个 —— 三种都能用
- `['COMBO']` 17 个 —— 只能在 SUPER 的 combo 里用（`generate_stats` `self_corr` `reduce_*`）
- `['SELECTION']` 2 个 —— 只能在 SUPER 的 selection 里用

---

## 4. 数据集类别 = 金字塔的「塔」

USA 共 **286 个数据集 / 75,926 个字段**，按 `cat` 分成 16 类（2026-11-18 本地库统计）：

| 塔（cat） | 字段数 | 数据集 | alphas=0 字段 |
|---|---|---|---|
| `model` | 18,971 | 69 | 7,009 |
| `analyst` | 17,215 | 25 | 5,443 |
| `pv` | 12,825 | 30 | 6,481 |
| `fundamental` | 11,041 | 23 | 1,956 |
| `other` | 9,203 | 56 | 4,746 |
| `news` | 2,548 | 26 | 281 |
| `sentiment` | 1,207 | 10 | 249 |
| `risk` | 941 | 7 | 72 |
| `option` | 619 | 6 | 51 |
| `earnings` | 588 | 6 | 2 |
| `socialmedia` | 232 | 5 | 62 |
| `insiders` | 185 | 5 | 2 |
| `macro` | 153 | 7 | 5 |
| `shortinterest` | 110 | 6 | 4 |
| `institutions` | 86 | 4 | **0** |
| `imbalance` | 2 | 1 | 0 |

**「点塔」= 让每个类别都至少有一个 alpha 命中。** 金字塔按类别计分，
你某个塔是 0，那一格就白丢。本项目 2026-11-18 的分布：USA 只有 `Model 17 / Other 4 / PV 8` 有数，
`Analyst / Option / News / Fundamental / Risk / Sentiment / Insiders / Institutions` 全是 0。

`option` 塔只有 6 个数据集、619 个字段、51 个免费字段——**这是最容易点亮的空塔**，
本次就是靠 `option40` 一次把 Option 塔打开（`USA/D1/OPTION` 主题命中，乘数 1.3X）。

---

## 5. IS / OS 是什么

| 缩写 | 全称 | 含义 |
|---|---|---|
| **IS** | In-Sample | **样本内**。你模拟时用的那段历史（本项目 `startDate=2014-01-01`、`endDate=2023-12-31`）。所有 Sharpe/Fitness/换手/margin 读数默认都是 IS |
| **OS** | Out-of-Sample | **样本外**。模拟窗口结束之后的数据，也就是提交后往前跑的真实表现。**提交前拿不到 OS 读数** |
| `testPeriod` | 测试期 | 在模拟窗口内部再留出一段不参与优化的区间，格式 `P#Y#M#D`，默认 `P0Y0M0D`（不留） |
| `componentActivation` | `IS` / `OS` | 控制组件在哪个区间激活，主要给 SUPER 用 |

**两个容易混的东西**

- `LOW_2Y_SHARPE` 检查：**最近 2 年的 Sharpe**，不是 OS。门槛 1.58。本次 `2r5L5Mo8` 是 3.38。
- 网页上的「Performance Comparison / Last Run: -」：提交前后的对比，未提交就是 `-`。

**[推断]** 主题、金字塔、竞赛乘数都只在 IS 读数上判定；OS 只影响提交后的实盘跟踪。未验证。

---

## 6. 指标与门槛

| 指标 | 公式 / 含义 | 门槛 |
|---|---|---|
| **Sharpe** | 年化收益 / 年化波动 | **≥ 1.58**（本账号实测门槛，不是通用 1.25） |
| **Fitness** | `Sharpe × sqrt(returns / max(turnover, 12.5%))` | **≥ 1.0** |
| **Turnover** | 日均换手 | 提交 1%~70%；**USA 主题要求 15%~30%** |
| **Returns** | 年化收益 | 无独立门槛，但决定 Fitness |
| **Margin** | 每单位换手赚多少，单位 bp | 越高越好，9~10bp 属优质 |
| **Drawdown** | 最大回撤 | 无硬门槛，看稳定性 |
| **SC**（Self Correlation） | 与自己已有 alpha 的相关性 | **< 0.70**，或 Sharpe 高 10% 以上可豁免 |
| **PC**（Prod Correlation） | 与全平台生产池的相关性 | **< 0.70**，或 Sharpe 高 10% 以上可豁免 |
| **PPC**（Power Pool Correlation） | 与 Power Pool 池的相关性 | **< 0.50**，或 Sharpe 高 10% 以上可豁免 |
| **Sub-universe Sharpe** | 在更小 universe 上的 Sharpe | ≥ 主 Sharpe 的 60~75%（随地区变，本次 USA 是 0.95） |

**Fitness 这条公式是全局最硬的约束 [实测]**：

```
fit = sh × sqrt(ret / max(tvr, 12.5%))
```

在 15%~30% 换手区间里要 `fit ≥ 1.0`，**Sharpe 必须 ≈ 2.0**（换手压到 15% 时 ≈1.8）。
这就是「USA 换手主题只有反转类信号能过」的根因——分析师类信号只有 1.4，Fitness 卡在 0.55~0.85。

---

## 7. 等级 / 点塔 / 主题 / 通道

平台上有**四套互不相同的加成体系**，`/check` 里各占一行：

| 体系 | 检查项名 | 作用 | 本次实测 |
|---|---|---|---|
| **金字塔（Pyramid）** | `MATCHES_PYRAMID` | 按数据集类别（§4 的 16 个塔）计分 | `USA/D1/OPTION` 命中，乘数 **1.3X**，`Effective pyramid count for Genius = 1` |
| **主题（Theme）** | `MATCHES_THEMES` | 有时限的加成活动，乘数 1X~3X | `USA/D1 turnover 15...30%` 乘数 2；`GLB/D1 Power Pool Nov'26` 乘数 1 |
| **竞赛（Competition）** | `MATCHES_COMPETITION` | AQP / ARC 等竞赛的独立评分 | `Alpha Quality Project November 2026`，当前 3 个 alpha，排名 125 |
| **通道（Channel）** | `REGULAR_SUBMISSION` / `POWER_POOL_SUBMISSION` | 决定这条 alpha 从哪个入口提交 | REGULAR 或 PP，PP 有独立配额 |

### 7.1 REGULAR 与 PP 的区别

| | REGULAR | PP（Power Pool） |
|---|---|---|
| PC | **硬门 < 0.70** | 由 PPC 替代，PC 降级为 WARNING |
| PPC | 不检查 | **硬门 < 0.50** |
| 配额 | `Alpha submissions 0 below quota of 4` | `Power Pool submissions 0 below quota of 1` + 月度 10 |
| 额外要求 | 无 | `regular.description` 三段式（Idea / Rationale for data used / Rationale for operators used）≥100 字符；**且必须命中一个 PP 主题** |

**[实测] PP 通道的两把钥匙**

1. 写描述：`PATCH /alphas/{id}` body `{"regular":{"description":"..."}}`。
   写完 `POWER_POOL_DESCRIPTION_LENGTH / FORMAT` 两项消失，`POWER_POOL_SUBMISSION` 出现，
   **`PROD_CORRELATION` 从 FAIL 降为 WARNING**（`2r5L5Mo8` PC 0.8417 FAIL → WARNING）。
2. PPC < 0.5。同一字段 decay 越高 PPC 越低：d12 0.5071 / d14 0.492 / d16 0.476。

**[实测] 但 PP 还有第三道门**：`PURE_POWER_POOL_THEME`。
USA 的 alpha 目前不命中任何 PP 主题（现存的 PP 主题只有 `GLB/D1 Power Pool Nov'26`），
所以 **USA 的 alpha 走不了 PP**，只能死磕 REGULAR 的 PC < 0.70。

---

## 8. 常用命令速查

```bash
# 环境：系统 python 没有 requests，联网脚本一律走 py.cmd
./py.cmd tools/query.py fields --region USA --ds <dataset> --limit 300
./py.cmd tools/check_one.py <alpha_id> --pc      # 全套门禁 + PC
./py.cmd -u tools/run_pool.py pump 20_batches/xxx.json --workers 1 --chunk 4
./py.cmd -u tools/run_pool.py collect xxx_a
./py.cmd tools/ra_run.py 20_batches/raXXX_a.json   # RA 必须单条发
```

```python
# 免费读 PC（不用跑 /check，不用等冷却）
GET /alphas/{id}/correlations/prod   ->  js["max"] 就是 PC

# 提交前后的对比（网页 Performance Comparison 的数据源）
GET /users/self/alphas/{id}/before-and-after-performance
```

**踩过的坑**

- `GET /alphas` → 405；列 alpha 用 `GET /users/self/alphas?status=ACTIVE`
- `GET /simulations` 列不出模拟；没有这个接口
- `/check` 有冷却，连打会 `THROTTLED`，要认 `Retry-After`
- 单条模拟不能放数组；batch 条数避开 `4n+1`
- `run_pool.py pump` 必须加 `-u`，否则块缓冲看不到日志
