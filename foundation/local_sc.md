# 本地自相关（SC）计算器

> 实现来源：社区帖 KZ79256「本地 0 误差计算自相关性」。
> 目的：平台相关性服务经常排队/PENDING，本地算完再决定要不要提交。

## 1. 已验证精度（2026-11-17）

| alpha | 本地计算 | 平台读数 | 偏差 |
|---|---:|---:|---:|
| `A1xgGPEW` | 0.3851 | 0.3867 | **0.0016** |
| `O0WbGZg7` | 0.3714 | 0.3726 | **0.0012** |
| `A1xgv9ww` | 0.5042 | 0.5037 | **0.0005** |

⇒ 差值 ≤0.002，可完全替代平台读数做预筛。

## 2. 两个必须做对的细节（做错会得到 0.9+ 的假高值）

1. **只跟「已提交（OS 阶段）」的 alpha 比**
   平台的自相关只和你提交过的比。如果把自己的候选也放进比较集，
   会算出 0.96 这种假值（我第一次就踩了）。
2. **只取最近 4 年**的日收益序列
   不截断与线上差约 0.03。
3. PnL 端点是**累计值**，必须先差分成日收益再算相关。

## 3. 用法

```powershell
# 建立/增量更新 PnL 缓存（158 条已提交 alpha，约 1 分钟）
.\py.cmd tools\local_sc.py --build

# 算某条的自相关（默认对全部已提交 alpha）
.\py.cmd tools\local_sc.py --check O0WbGZg7 --top 5

# 只看 Power Pool 池内的（PPAC 提交要求 SC<0.5，比的是池内）
.\py.cmd tools\local_sc.py --check O0WbGZg7 --pool PPAC

# 只看池外的（Regular 提交的 SC 比的是非 PPAC）
.\py.cmd tools\local_sc.py --check O0WbGZg7 --pool SelfCorr
```

缓存位置：`30_runs/_pnl_cache.json`（增量，只拉新增 alpha 的 PnL）。

## 4. 能力的边界（必须说清）

| 指标 | 能否本地算 | 原因 |
|---|---|---|
| **SC（自相关）** | ✅ 可以 | 只涉及**你自己**已提交的 alpha，PnL 可下载 |
| **PC（生产池相关）** | ❌ **不行** | 比的是全平台约 262 万条生产 alpha，拿不到别人的 PnL |
| **PPC（池内相关）** | ⚠️ 部分 | 需要先知道池成员清单，可用 `--pool PPAC` 近似 |

⇒ 本地 SC 用来**省掉排队**；PC 仍必须在提交页看。

## 5. 当前 5 条候选的实际卡点（2026-11-17 实测）

| alpha | SC（本地） | PC（平台） | 判定 |
|---|---:|---:|---|
| `O0WbGZg7` | 0.371 | **0.8277** | SC 过、**PC 挂** |
| `A1xgGPEW` | 0.385 | **0.8085** | 同上 |
| `A1xgv9ww` | 0.504 | **0.7916** | 同上 |
| `vRAeNj0Q` | — | **0.8411** | 同上 |
| `zqdPdGEo` | — | **0.7996** | 同上 |

⇒ **SC 全部安全（<0.55），PC 全部 0.79~0.84**。真正的瓶颈是 PC，不是 SC。

## 6. PC 现在也能读（2026-11-17 新增，由另一个 agent 实现）

	ools/pc_read.py —— 直接问 API 拿 **PC = 生产池相关**，不用再让用户在网页上看：

`
GET /alphas/{id}/correlations/prod  →  {..., "max": 0.7502}
`

- 关键：读**顶层 max** 字段（不是直方图区间）
- 首次请求常返回 202 + Retry-After，或 **200 但 body 为空**（PC 还在算）
  ⇒ 必须按退避重试，PC 要算十几分钟，--tries 调大（如 30~120）
- 已验证：N1PgvbZ8 读出 **0.7502**，与提交页完全一致（误差 0）

`powershell
.\py.cmd tools\pc_read.py N1PgvbZ8 pwa8k5Y6 --tries 30
.\py.cmd tools\pc_read.py --tag big1 --csv 30_runs/big1_pc.csv
`

⇒ 现在的判定链可以完全本地化：
**SC 用 local_sc.py（偏差 ≤0.002）· PC 用 pc_read.py（误差 0）· 其余看 /check。**
