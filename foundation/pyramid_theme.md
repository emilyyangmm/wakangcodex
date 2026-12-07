# 点塔与主题现状（as-of 2026-11-16）

> 来源：平台 Power Pool 页面「Category × Region」矩阵（用户截图）+ 本项目实测。
> **PPC（Power Pool 通道）只在 GLB 存在 ⇒ 要做 PPAC，只能在 GLB 跑。**

## 1. 已入池 alpha 的类目分布（点塔进度）

| Category | USA | GLB | 说明 |
|---|---:|---:|---|
| Analyst | 0 | **3** | GLB 已有塔 |
| Broker | — | — | 两边都空 |
| Earnings | 0 | **0** | 空缺 |
| Fundamental | 0 | **0** | 空缺 |
| Imbalance | — | 0 | 空缺 |
| Insiders | 0 | **0** | 空缺 |
| Institutions | 0 | **0** | 空缺 |
| Macro | 0 | **1** | GLB 有 1 |
| Model | **15** | **7** | 最拥挤的类目（USA 15 / GLB 7） |
| News | **1** | 0 | USA 有 1 |
| Option | 0 | **0** | 空缺 |
| Other | **4** | **3** | — |
| Price Volume | **6** | **4** | 第二大 |
| Risk | 0 | **0** | 空缺 |
| Sentiment | 0 | **0** | 空缺 |
| Short Interest | 0 | **0** | 空缺 |
| Social Media | 0 | **0** | 空缺 |

## 2. 结论（直接指导行动）

1. **PP 通道只有 GLB** ⇒ USA 的 `6XMYKY05`（Sharpe 2.25、PPC 0.3755）**本月交不掉**，
   它命中的 `USA/D1 turnover 15...30% Theme` 不是 Power Pool 主题。
2. **GLB 已有的类目**：Analyst(3)、Macro(1)、Model(7)、Other(3)、Price Volume(4)
   ⇒ 在这些类目里再堆，边际价值低（且 Model 最拥挤，PC 风险最高）。
3. **GLB 空缺的类目（=新塔）**：
   `Earnings / Fundamental / Insiders / Institutions / Option / Risk / Sentiment /
   Short Interest / Social Media / Broker / Imbalance`
   ⇒ **点塔应该优先打这些**，每开一个新类目就是一座新塔。

## 3. GLB PPAC 的硬条件（官方）

```
≤8 算子 · ≤3 字段 · Sharpe ≥ 1 · 通过 Fitness/Turnover/权重/SUBU
自相关(对 Power Pool) < 0.5 · 风险中性化(RAM/STATISTICAL/CROWDING/FAST/SLOW/SLOW_AND_FAST)
必须命中 Power Pool Theme（GLB/D1 Power Pool Nov'26）
```

## 4. 行动清单

1. 在 GLB 空缺类目里各选 1~2 个字段（甜点区：新上架 × alpha 数 1~20）
2. 每个字段：`group_rank(F, sector/country)`，`CROWDING`，decay 2~4
3. 跑完看三项：`Sharpe>1`、`POWER_POOL_CORRELATION<0.5`、`MATCHES_THEMES` 是否含 GLB PP 主题
4. 命中的立刻进交付清单
