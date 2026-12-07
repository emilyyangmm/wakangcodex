# 论坛关键规则摘要（2026-11-19 抓取，30 帖）

> 来源：顾问专属中文论坛 topic 18910956638743，`tools/forum_fetch.py` 抓取，
> 全文在 `30_runs/forum_all.txt`（18 万字符）。

---

## 1. 🔴 当前 Power Pool Theme（决定能否提交）

**`GLB/D1 Power Pool Nov'26`**（2026-10-26 ~ 11-22）

| 项 | 要求 |
|---|---|
| 区域 | **GLB** |
| Delay | **1** |
| 硬条件 | **AMER Sharpe > 1** |
| 推荐数据集（33 个） | `pv1`、`model77`、`model110`、`model26`、`analyst15`、`fundamental23`、`model38` 等 |

**推论**：我们之前一直以为 PP 主题要求“三区同向”，**错**。
真正条件就是 **GLB + D1 + AMER Sharpe > 1**。
`vRAdzZXQ`（risk70）主题不匹配的原因找到了：**risk70 不在推荐数据集里**。

---

## 2. 🔴 PP + ATOM 不受提交配额限制

| 类型 | 每天 1 个 | 每自然月每范围 10 个 |
|---|---|---|
| 纯 Power Pool | **受限** | **受限** |
| **Power Pool + ATOM** | **不受限** | **不受限** |
| Power Pool + Regular | 不受限 | 不受限 |

ATOM = 单一数据集（`country`/`exchange`/`market`/`sector`/`industry`/`subindustry` 等分组字段除外）。

⇒ **最优方向：GLB D1 上做单字段 ATOM 的 PP Alpha**，既匹配当前 theme，又不占 PP 配额。

---

## 3. 官方 ATOM PP 模板（TIPS 001）

```
group_neutralize(
    vector_neut(
        ts_median(ts_backfill(FIELD, 60), 20),
        ts_median(ts_backfill(FIELD, 60), 250)
    ),
    country
)
```

| 片段 | 作用 |
|---|---|
| `ts_backfill(F,60)` | 补齐缺失（分析师/模型数据不是每日更新）；**不计入 PP 的 8 算子限制** |
| `ts_median(…,20)` | 近一个月中位水平（抗极值） |
| `ts_median(…,250)` | 近一年常态水平（公司自身基准） |
| `vector_neut(短, 长)` | 剔除短期中能被长期解释的部分，只留“相对自身常态的变化” |
| `group_neutralize(…, country)` | GLB 多国家，**国家内部**比较 |

**可调**：窗口长度、`ts_median` vs `ts_mean`、`vector_neut` vs 简单相减、`country` vs `industry`。

---

## 4. Theme 机制（TIPS 003）

- **Package 影响**：命中 Theme → Multiplier 放大 **Quality Factor** → 影响每日 Base Payment（不影响季度奖金）
- **质量/数量因子是相对其他顾问缩放的**，3 倍不等于收入 3 倍
- 三类 Theme：
  1. **日常 Alpha Theme**（全平台 / 个人）
  2. **Power Pool Theme**（规定区域+Delay+条件）← 决定纯 PP 能否提交
  3. **Pyramid Theme**（区域×Delay×数据集类别，使用率越低倍数越高，每天可能变）
- 查看方式：`Announcement` / 回测结果的 `IS Testing Status`（WARNING 下面列的是**未命中**的）

---

## 5. 其他高价值帖（待读）

| post id | 标题 | 为什么重要 |
|---|---|---|
| `44941582150295` | GLB/D1 Power Pool 入门：从 USA 到 GLB 的实操 | USA 只是筛选环境，USA Sharpe ≠ GLB AMER Sharpe |
| `44713280965527` | 两区过、一区不过 | 正是我们 EUR/USA 的形态 |
| `44702803938583` | RECAP：RA 的 Evidence/Claim/Audit/Repair 流水线 | RA 批量化治理 |
| `44819524884247` | PPA COMBINE 池当账本 | 池成员关系管理 |
| `44770798147735` | 表达式越长越复杂是误区 | 直接反驳“堆算子” |
| `44770224727575` | VF 曲线与多样性诊断 | 六维提升路径 |
| `44795580496023` | AQP 全规则 | 比赛 |
| 社区帖（被引用） | 《10 个超级高效好用的 ARC/GLB 模板》 | 含 F7 与另外 9 个模板家族、低使用率数据集清单 |
