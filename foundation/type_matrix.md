# WorldQuant BRAIN 运算符 × 输入类型 兼容矩阵

> ⚠️ **这份文件只回答「能不能用」（语法/类型兼容），不回答「该不该用」（效果）。**
>
> 两层是串联的，必须都过：
> 1. **本文**：字段类型 × 算子 → 是否合法（`vec_avg(MATRIX)` 会**静默失败**；GROUP 进数值算子报 unit 错；VECTOR 进普通算子报 event 错）
> 2. **`lessons.md` §8.1**：字段的经济类型 × 算子 → 是否**有效**
>    实测同一组合法算子的效果差 20 倍：
>    | 字段 | ts_rank22 | level |
>    |---|---:|---:|
>    | 期权 ATM 波动率 | **1.94** | 0.09 |
>    | 分析师估计计数 | 1.43 | **1.91** |
>
> ⇒ 判定顺序：**先按本文排除非法组合，再按经济类型配对算子，最后才回测。**
>
> 全部结论来自 2026-10-21 平台实测（USA / TOP3000 / delay=1 / STATISTICAL / decay=4），
> 不是从函数名推断。原始记录：`_typetest_results.json`、`_typetest_extra.json`。

---

## 0. 结论摘要（先看这五条）

1. **`rank(vec_avg(...))` 完全可用** —— 实测 COMPLETE，alpha `mLYmJ8d6`，Sharpe 0.12。
   这是 VECTOR 字段进入常规信号流程的标准写法。
2. **"EVENT" 不是字段类型**。`/data-fields?type=EVENT` 返回 **count=0**。
   平台字段类型只有 **MATRIX / VECTOR / GROUP / UNIVERSE** 四种。
3. **"EVENT" 是运算符层的内部术语，指的就是 VECTOR**。原文报错：
   `Operator rank does not support event inputs.`
4. **解包 VECTOR 只有 Vector 类 7 个算子这一条路**。Reduce 类 14 个（`reduce_avg` 等）
   `scope` 全是 `["COMBO"]`，**在 regular alpha 里根本不能用**。
5. **最危险的坑**：`vec_avg(MATRIX)` 不报类型错误，而是**静默 FAIL**（无 message、无 alpha）。
   写错了不会有人告诉你，只会白跑一次配额。

---

## 1. 前提纠正：EVENT 到底是什么

你的表里列了 MATRIX / VECTOR / EVENT 三列。实测结果：

| 检查 | 命令 / 表达式 | 结果 |
|---|---|---|
| 平台是否有 EVENT 字段 | `/data-fields?type=EVENT` | `count = 0`（**不存在**） |
| 平台有哪些字段类型 | `/data-fields?type=X` | MATRIX 10000+ / VECTOR 10000+ / GROUP 2041 / UNIVERSE 7 |
| VECTOR 字段喂给 rank | `rank(mdl354_group_pt1d_mtl_dlyspe)` | `Operator rank does not support event inputs.` |

**所以：`EVENT` = 运算符对 VECTOR 输入的称呼。** 你的表里「VECTOR 需先转换」和
「EVENT 已知直接输入报错」说的其实是**同一件事**，可以合并成一行。

真正的类型维度是三种（UNIVERSE 不进表达式）：

| 类型 | 本质 | 在表达式里的角色 |
|---|---|---|
| **MATRIX** | 每股票每天一个标量 | 一切常规算子的正常输入 |
| **VECTOR** | 每股票每天一个数组（运算符称 "event"） | 必须先 `vec_*` 解包成 MATRIX |
| **GROUP** | 分类标签，带 `Unit[Group:1]` 单位 | 只能当 `group_*` 的分组参数，不能当主输入 |

---

## 2. 两道独立校验（这决定了报错长什么样）

平台不是用一套「类型表」判断，而是两道**互不相干**的检查：

| 校验 | 触发条件 | 报错模板 |
|---|---|---|
| **event 校验** | VECTOR 进了不支持 event 的算子 | `Operator {op} does not support event inputs.` |
| **unit 校验** | GROUP 进了要数值的算子 | `Incompatible unit for input of "{op}" at index 0, expected "Unit[]", found "Unit[Group:1]".` |

这就是为什么 GROUP 和 VECTOR 报错完全不同——前者是**单位不匹配**，后者是**事件输入不支持**。
按报错文本就能反推是哪一类问题。

---

## 3. 兼容矩阵（实测，✅=跑出 alpha，❌=报错，⚠️=静默失败）

| 运算符 | MATRIX | VECTOR（=EVENT） | GROUP | 备注 |
|---|---|---|---|---|
| **rank** | ✅ Sharpe 0.28 | ❌ `does not support event inputs` | ❌ `Unit[Group:1]` | 需先 `vec_avg()` |
| **ts_delta** | ✅ Sharpe −0.51 | ❌ `does not support event inputs` | ❌ `Unit[Group:1]` | 同上 |
| **vec_avg** | ⚠️ **FAIL（静默）** | ✅ Sharpe 0.16 | ❌ `Unit[Group:1]` | **只对 VECTOR 有意义** |
| **group_rank** | ✅ Sharpe 0.27 | ❌ `does not support event inputs` | ❌ 作主输入；✅ 作第二参数 | `group_rank(x, industry)` 中 group 位置合法 |

### 组合链路（VECTOR 的正确用法）

| 表达式 | 结果 | 说明 |
|---|---|---|
| `vec_avg(V)` | ✅ 0.16 | 解包，输出 MATRIX |
| `rank(vec_avg(V))` | ✅ 0.12 | 横截面排名 |
| `group_rank(vec_avg(V), industry)` | ✅ **0.49** | 组内排名，本次最高 |
| `ts_delta(vec_avg(V), 5)` | ✅ 链路合法* | 解包后做时序 |
| `vec_avg(ts_delta(V, 5))` | ❌ `ts_delta does not support event inputs` | **反向顺序直接报错** |
| `group_rank(ts_delta(vec_avg(V), 5), industry)` | ✅ −0.01 | 完整链路，内含上一行式子 |
| `group_rank(close, sector)` | ✅ 0.33 | MATRIX 换分组轴正常 |

\* 该条单独提交时轮询超时未取回 alpha，但它的内层式子被下一行的完整链路
`group_rank(ts_delta(vec_avg(V),5), industry)` 成功执行，**等价于已验证**。

**由此确定一条硬规则：`vec_*` 解包必须发生在表达式最内层。**
先对 VECTOR 做任何 ts / cross-sectional 运算都会立刻报 event 错——
运算符不会「先运算再自动解包」，它根本不接受 event 输入。

> 注：Sharpe 数值只用于证明「表达式合法且产出有效结果」，不是信号质量评价——
> `close` 这类基础价量字段本身就是弱信号。

---

## 4. 报错原文对照表（可直接拿去匹配日志）

| 报错原文 | 含义 | 改法 |
|---|---|---|
| `Operator rank does not support event inputs.` | 把 VECTOR 直接喂给了 rank | `rank(vec_avg(F))` |
| `Operator ts_delta does not support event inputs.` | 同上，ts 类 | `ts_delta(vec_avg(F), d)` |
| `Operator group_rank does not support event inputs.` | 同上，group 类 | `group_rank(vec_avg(F), industry)` |
| `Incompatible unit for input of "rank" at index 0, expected "Unit[]", found "Unit[Group:1]".` | 把 GROUP 字段当数值用了 | GROUP 只能放 `group_*` 的第二参数位 |
| （无 message，sim 状态 `FAIL`） | `vec_avg(MATRIX)` | 该字段本来就是 MATRIX，去掉 `vec_avg()` |

**注意最后一行**：它没有报错文本。在批量跑批里这类失败最难查，只能靠 `sim_status=FAIL`
且 `alpha_id=None` 识别。这正是需要 `field_type_guard.py` 在**提交前**拦下来的原因。

---

## 5. mdl354 这类字段到底该怎么处理

mdl354 的字段（如 `mdl354_group_pt1d_mtl_dlyspe`，描述是
"Ratio of diluted earnings per share for last 12 months to price"）在平台上是：

```
type = VECTOR    coverage = 1.0    dataset = model354 (Comprehensive Factor Analytics Data)
```

**关键认知**：它的内容是**每股票一个标量**（EPS/LTM ÷ 价格），但被 model354 数据集
整体以向量格式封装。也就是说，**它缺的只是「解包」这一步，不是缺信号**。

标准处理流程（三步，不要跳）：

```python
# 1. 查类型（提交前必做）
#    type=VECTOR -> 必须解包；type=MATRIX -> 直接可用；type=GROUP -> 只能当分组
python field_type_guard.py mdl354_group_pt1d_mtl_dlyspe

# 2. 最内层解包成 MATRIX（7 选 1，按语义挑）
vec_avg(F)      # 均值——最常用，语义最稳
vec_sum(F)      # 求和
vec_max(F)      # 最大
vec_min(F)      # 最小
vec_range(F)    # 极差
vec_stddev(F)   # 离散度（可当独立信号用）
vec_count(F)    # 元素个数（覆盖度代理）

# 3. 解包后再接常规算子
rank(vec_avg(F))
group_rank(vec_avg(F), industry)
ts_delta(vec_avg(F), 5)
```

**不要做的事**：

- ❌ 直接 `rank(F)` / `ts_delta(F,5)` / `group_rank(F, industry)` → event 报错
- ❌ 用 `reduce_avg(F)` → 它是 COMBO-only，regular 表达式里不允许
- ❌ 对 MATRIX 字段套 `vec_avg()` → 静默 FAIL，白花配额
- ❌ 先做时序再解包（`vec_avg(ts_delta(F,5))`）→ 实测报 event 错，解包必须在最内层

---

## 6. 为什么 Reduce 类不能用来解包（容易踩）

平台 103 个算子里，**17 个是 COMBO-only**：

```
generate_stats, combo_a, self_corr,
reduce_ir, reduce_avg, reduce_powersum, reduce_max, reduce_min, reduce_norm,
reduce_sum, reduce_range, reduce_percentage, reduce_skewness, reduce_count,
reduce_kurtosis, reduce_choose, reduce_stddev
```

Reduce 类 **14 个全部 `scope = ["COMBO"]`**。它们在 SuperAlpha / COMBO 上下文里能对
多维矩阵降维，但**不能出现在 regular alpha 的表达式里**。

⇒ 解包 VECTOR 的唯一合法途径是 **Vector 类 7 个 `vec_*`**（`scope = COMBO + REGULAR`）。

---

## 7. 三张表怎么串起来（你提的基础资料架构）

| 资料 | 回答的问题 | 来源 | 落地文件 |
|---|---|---|---|
| 36 万字段表 | **研究什么** | `/data-fields` 全库 | 已有的字段研究表 |
| 运算符表（104 行） | **怎么算** | `/operators` + `/operators/{name}` 文档 | `阿尔法.xls` 的「运算符」sheet |
| **类型兼容矩阵（本文件）** | **两者能不能对接** | 14 条实测 | `运算符类型兼容矩阵.md` |

准入规则（建议固化成流程）：

```
字段 → 查 type
  ├─ MATRIX → 直接写算子                    ✅ 放行
  ├─ VECTOR → 必须 vec_* 解包后再写算子      ⚠️ 改写后放行
  ├─ GROUP  → 只能当 group_* 的第二参数      ⚠️ 改写后放行
  └─ 其它   → 人工确认                        ⛔ 拦下
```

这个规则已经工程化成 `field_type_guard.py`：

```bash
python field_type_guard.py close mdl354_group_pt1d_mtl_dlyspe industry
# 输出每个字段的 type / coverage / 建议写法，并列出需要改写的地方
```

在批量跑批前跑一遍，能消掉两类白跑：event 报错、以及最隐蔽的 `vec_avg(MATRIX)` 静默 FAIL。

---

## 8. 影响面：这不是边缘问题，而是主战场

各地区的字段类型构成（每区按 offset 顺序抽样 200 个字段）：

| 地区 | Universe | VECTOR 占比 | MATRIX 占比 |
|---|---|---:|---:|
| USA | TOP3000 | **16%** | 84% |
| GLB | TOPDIV3000 | 58% | 42% |
| HKG | TOP800 | **75%** | 25% |
| IND | TOP500 | **76%** | 24% |
| CHN | TOP2000U | **80%** | 20% |

**结论：USA 是 MATRIX 主场，IND / HKG / CHN 是 VECTOR 主场。**

这解释了项目历史上的一个隐性浪费：P1（24 条）与 P2 第一阶段（12 条）的字段预检**全是 MATRIX**，
说明选字段时实际上被「能不能直接写 `group_rank(F, industry)`」这个隐形门槛筛过一遍——
在 IND/HKG/CHN 上，这等于**自动丢掉了约 3/4 的候选池**。

以后在这些地区挖矿，`vec_*` 解包不是可选优化，而是**进入大部分字段的唯一入口**。

> 抽样说明：按 offset 顺序取前 200 条，可能受数据集排序影响，绝对比例会浮动，
> 但 USA 16% 与 CHN 80% 的量级差是稳定的。

---

## 9. 平台元数据的边界（一个必须知道的限制）

`/operators` 列表接口**不含任何类型信息**，只有：

```
name, category, scope, definition, description, documentation, level
```

其中 `scope` 是 `REGULAR / SELECTION / COMBO` 的作用域，**不是数据类型**。

`/operators/{name}` 单个文档接口返回的是**自然语言说明 + 计算示例**，也没有结构化类型签名。
所以「通过 Operator 元数据确认类型限制」这条路，平台只给到自然语言层面。

**结论：类型兼容性只能靠实测确认。** 本文档的矩阵就是实测结果。
需要新增算子时，照 `_typetest.py` 的模式加一行 `TESTS` 即可。

---

## 10. 尚未覆盖、按需再测

- `vec_stddev` / `vec_count` 等其余 5 个 `vec_*` 在真实信号上的表现（本次只验证了 `vec_avg`）
- VECTOR 字段在 `trade_when` / `bucket` / `quantile` 下的行为
- 各地区的 GROUP 字段清单差异（`industry` / `sector` / `subindustry` 之外还有哪些）
- `UNIVERSE` 类型字段能否进表达式（目前判定为「不能」，未实测）
