# 官方 Alpha Machine（一阶 / 二阶 / 三阶）

> 来源：`C:\Users\杨文新\Desktop\挖矿052\consultant(2)\consultant\`
> 核心文件：`machine_lib.py`（720 行）、`Alpha Machine.ipynb`
> 我们的适配实现：`tools/stage1.py`

## 1. 官方工厂规格（一字不改照抄）

```python
basic_ops = ["reverse", "inverse", "rank", "zscore", "quantile", "normalize"]

ts_ops = ["ts_rank", "ts_zscore", "ts_delta", "ts_sum", "ts_delay",
          "ts_std_dev", "ts_mean", "ts_arg_min", "ts_arg_max",
          "ts_scale", "ts_quantile"]

ops_set = basic_ops + ts_ops
ts 窗口 = [5, 22, 66, 120, 240]
```

**字段预处理**（`process_datafields`）：

```python
"winsorize(ts_backfill(%s, 120), std=4)" % field     # MATRIX
"vec_avg(...)" / "vec_sum(...)"                       # VECTOR（官方默认只这两个）
```

⇒ **每个 MATRIX 字段产出 1 + 6 + 11×5 = 62 条一阶表达式**
（`reverse` 承担了"取反"的活，所以裸表达式本身也保留一条）

## 2. 三阶流程（notebook 原样）

| 阶 | 生成 | 并发参数 | 门槛 |
|---|---|---|---|
| **一阶** | `first_order_factory(pc_fields, ts_ops)` | `load_task_pool(list, 8, 6)` | `get_alphas(..., 1.2, 0.7)` |
| **二阶** | `get_group_second_order_factory([expr], ["group_neutralize","group_rank","group_zscore"], "USA")` | `load_task_pool(list, 10, 8)` | `get_alphas(..., 1.3, 0.8)` |
| **三阶** | `trade_when_factory("trade_when", expr, "USA")` | `load_task_pool(list, 10, 7)` | `get_alphas(..., 1.58, 1.0)` |

每阶之间都做 **`prune(tracker, prefix, 5)`** —— 每个字段只保留 Sharpe 前 5 条。

最后 `check_submission(stone_bag, gold_bag, 0)` → `view_alphas(gold_bag)` **人工提交**。

## 3. 我们之前漏掉的三件事（价值最大的部分）

### 3.1 一阶包含"裸字段"
官方 `first_order_factory` 第一条就是字段本身（只套 winsorize+backfill，不加算子）。
我们之前直接从 `group_rank(ts_delta(...))` 开始，**跳过了 level 这一整类信号**。

### 3.2 负 Sharpe 要取反
`get_alphas` 里：

```python
if sharpe < -sharpe_th:
    exp = "-%s" % exp
```

**一半一阶结果的 Sharpe 是负的，取反后可用 ⇒ 产量直接翻倍。**

### 3.3 按换手建议 decay
```python
turnover > 0.7 → decay*4 ；> 0.6 → decay*3+3 ；> 0.5 → decay*3
turnover > 0.4 → decay*2 ；> 0.35 → decay+4 ；> 0.3 → decay+2
```
比我们手动调 decay 更有依据。

### 3.4 还有两个筛选条件
- `(longCount + shortCount) > 100` —— 持仓股票数太少的不算候选
- `prune` 的去重键是**字段名**（含符号），保证同字段不堆叠

## 4. 我们的实现

| 官方 | 我们 |
|---|---|
| `first_order_factory` | `tools/stage1.py`（62 条/字段，规格一致）|
| `multi_simulate` | `tools/wave.py run`（更快：单次登录 + 分批 POST 后统一轮询）|
| `get_alphas` | `tools/funnel.py` / `tools/analyze_batch.py`（含负 Sharpe 取反待补）|
| `prune` | 待补 |
| 二/三阶工厂 | 待补（`group_factory` / `trade_when_factory` / `ts_comp_factory` / `twin_field_factory`）|

### 用法

```powershell
Set-Location 'E:\我的项目\8挖矿项目\brain-lab'
.\py.cmd tools\stage1.py <dataset_id> --fields 5
.\py.cmd -u tools\wave.py produce 20_batches\s1_<dataset>.json
.\py.cmd -u tools\wave.py run s1_<dataset> --workers 1 --batch 4
```

## 5. 选数据集的经验（来自 notebook）

- 先 `random.shuffle` 采样评估一个数据集的**潜力**（不要一上来全量）
- 一阶用 `TOP1000`，二三阶换 `TOP3000`（官方 notebook 就这么做的）
- 中性化固定 `SUBINDUSTRY`
