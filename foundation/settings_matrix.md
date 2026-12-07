# 各地区标准参数矩阵（从自己已提交的 157 条 ACTIVE alpha 统计，as-of 2026-11-16）

> 来源：`GET /users/self/alphas?status=ACTIVE` 的 `settings` 字段，按 region 聚合。
> **用法：新 batch 的 settings 先照这张表取，不要自己猜。**

## 全体通用（所有地区一致）

```
instrumentType : EQUITY
delay          : 1
truncation     : 0.08        ← 157 条里 100% 都是 0.08
pasteurization : ON
unitHandling   : VERIFY
language       : FASTEXPR
maxPosition    : OFF
startDate      : 2014-01-01（少数 2019-01-01）
endDate        : 2023-12-31
simulationMode : FULL
```

## 按地区（取「最高频签名」）

### USA（74 条）
| 参数 | 最高频 | 次高频 |
|---|---|---|
| universe | **TOP3000**（71/74） | TOP500、ILLIQUID_MINVOL1M |
| neutralization | **SUBINDUSTRY**（53） | MARKET(7)、STATISTICAL(7)、SECTOR(4) |
| decay | **6**（31） | 8(22)、10(8)、4(4) |
| maxTrade | OFF（26）/ ON（多数） | — |
| startDate | 2019-01-01（26）/ 2014-01-01 | — |

> ⚠️ USA 有 26 条用 `startDate 2019-01-01` + `maxTrade OFF`，这是一套**不同的起测口径**，
> 与 2014 起的不可混用比较。

### GLB（30 条）
| 参数 | 最高频 |
|---|---|
| universe | **TOPDIV3000（30/30，唯一）** |
| neutralization | **STATISTICAL**（15），其次 SUBINDUSTRY(7)、INDUSTRY(3)、SECTOR(2) |
| decay | **10**（17），其次 8(5)、6(3)、15(3) |
| truncation | 0.08 |

> 🔴 **GLB 必须用 `TOPDIV3000`**。用 TOP3000 会报 `took too much resource`；
> 用 TOP1200 直接 400：`Universe TOP1200 is not available for ... region GLB`。

### IND（28 条）
| 参数 | 最高频 |
|---|---|
| universe | **TOP500（28/28）** |
| neutralization | **STATISTICAL**（23） |
| decay | **4**（17），其次 20(4)、10(3)、15(3) |
| maxTrade | OFF（多数） |

### HKG（13 条）
| 参数 | 最高频 |
|---|---|
| universe | **TOP800**（7）/ TOP500（6） |
| neutralization | **MARKET**（7），其次 INDUSTRY(4) |
| decay | **15**（10） |

### ASI / DEU（各 3 条）
| 参数 | 值 |
|---|---|
| universe | **TOP500** |
| neutralization | FAST（2）/ SECTOR、INDUSTRY |
| decay | **15** |

### GBR（3 条）
| 参数 | 值 |
|---|---|
| universe | **TOP700** |
| neutralization | STATISTICAL / FAST / MARKET |
| decay | 15 |

### KOR（3 条）
| 参数 | 值 |
|---|---|
| universe | **TOP600** |
| neutralization | STATISTICAL(2) / MARKET |
| decay | 1 或 15 |

## PPAC 专用叠加要求

PPAC 要求中性化 ∈ {`RAM`,`STATISTICAL`,`CROWDING`,`FAST`,`SLOW`,`SLOW_AND_FAST`}
⇒ 各地区的 PPAC 变体应优先用该区最高频的**风险中性化**：

| 地区 | 常规最高频中性化 | PPAC 该用 |
|---|---|---|
| USA | SUBINDUSTRY（不合格） | **STATISTICAL**（7 条已有先例） |
| GLB | **STATISTICAL**（已合格） | STATISTICAL |
| IND | **STATISTICAL** | STATISTICAL |
| HKG | MARKET（不合格） | **FAST** 或 STATISTICAL |
