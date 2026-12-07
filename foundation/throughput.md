# 回测吞吐手册：如何跑满每日配额

> 2026-11-16 实测。老师原话：**「AI 生产表达式，回测器去回测；纯用 AI 跑串行工作流都浪费资源。」**

---

## 0. 🔴 2026-11-18 平台新规（改变了整个策略）

| 规则 | 影响 |
|---|---|
| **只用 `Alphas = 0` 字段的模拟，不占每日 5000 配额** | 免费池：**USA 10,445 字段 / GLB 2,897 字段** |
| 混入**任意 1 个** `Alphas > 0` 字段 ⇒ 占配额 | 必须严格单字段 alphas=0，不能混 |
| PV1 支撑字段（currency/country/exchange/sector/industry/subindustry/market/split/adjfactor）可与 alphas=0 同用**仍免费** | 分组照常做 |
| alphas=0 名单**锁定至 12/6** | 期间可放心跑，不会中途失效 |
| **并发 8 槽，但 GLB 每条占 2 槽** | ⇒ **GLB 最多同时 4 条**；USA 8 条 |

**推论**
1. 配额不再是瓶颈，**并发槽才是**。免费字段可以无限跑，但受槽限制。
2. GLB 的等效吞吐只有 USA 的一半（同样槽数下）。
3. 免费字段天然冷门 ⇒ **出 alpha 时事前 PC 预期低**，正好补我们 PC 普遍 0.8 的死穴。
4. 工具：`tools/gen_free.py`（只挑 alphas=0，分组只用支撑字段），已生成 `glb0`（576 条 / 24 数据集）。
5. 实测（GLB，2 条并发）：**0.8 条/分钟**；USA 单请求串行 3.5 条/分钟。

---

## 1. 为什么之前一天只有 200~300 条

| 环节 | 旧做法 | 问题 |
|---|---|---|
| 生成 | AI 现想 4~8 个表达式 | 慢，且占用了本该回测的时间 |
| 提交 | 一批跑完才发下一批 | 串行，等待期间平台闲置 |
| 收集 | 逐批等结果 | 同上 |

⇒ AI 的思考时间与回测排队**串在一起**，吞吐被最慢的一环卡死。

## 2. 正确架构：三段分离

```
生成（离线）：字段 × 一阶算子 × 二阶分组 × decay → 几百~几千条表达式（JSONL）
提交（泵）  ：发 8 条 → 等这批完成 → 立刻发下一批
收集（批量）：拿 children → 逐个取 alpha → 落 results.json
```

工具：
- `tools/gen_grid.py` —— 从 `field_meta` 自动生成网格
- `tools/run_pool.py pump <spec>` —— 泵式提交（自带节流）
- `tools/run_pool.py collect <tag>` —— 批量收指标，幂等可重跑

## 3. 平台硬限制（实测，务必遵守）

| 限制 | 数值 | 说明 |
|---|---|---|
| **并发 multi-sim 请求** | **8** | 🔴 **2026-11-17 实测确认**：8 个请求 × 8 子模拟 = 64 并发，**零 429** |
| **单请求子模拟数** | 2 ~ 10 | 单条提交必须**不带数组** |
| 超过请求并发 | HTTP 429 `CONCURRENT_SIMULATION_LIMIT_EXCEEDED` | 社区经验：8×6 / 8×7 最稳，8×10 容易被退回 |
| multi-sim 返回结构 | `{"children":[...], "status":...}` | **子模拟才有 `alpha` 字段** |
| 提交耗时 | 极快 | 8 个 chunk 提交仅数秒 |

> ⚠️ 早期误判：我曾用「3 请求 × 10 子模拟」得到 429，就以为上限是「子模拟总数 ≈ 8」。
> 2026-11-17 的受控测试推翻了这个结论：**上限是「并发请求数」= 8**。
> 那次 429 的真实原因是我自己还有其他批次在跑，叠加后超了。

## 4. 吞吐换算（2026-11-17 实测三种模式）

| 模式 | 命令 | 实测速率 | 换算日均 |
|---|---|---:|---:|
| 单请求串行（pump） | `pump --chunk 4` | 3.5 条/分钟（USA） | ~1700 |
| 单请求串行（GLB） | `pump --chunk 4` | **0.6 条/分钟** | ~860 |
| **8 请求并发** | **`submit --workers 8 --chunk 8`** | **~5.3 条/分钟** | **~2500+** |
| 社区口径（8×6~8×7 持续供） | — | — | 3000~5000+ |

**关键判断：并发不等于线性提速。**
64 个并发跑完约 12 分钟（5.3 条/分钟），只比单请求快 1.5 倍——
说明平台在负载高时**每个 sim 会更慢**。
⇒ 想接近 5000，靠的是**持续不断供**（提交完这批立刻发下一批，不留空窗），
而不是无限加并发。

## 5. 命中率（实测）

第一批 70 条（40 字段 × 4 算子 × 2 分组 的子集）：
**3 条过线（Sharpe≥1.58 且 Fitness≥1.0）= 4.3%**

对比之前「几百条出 1 条」，命中率高一个量级，原因是：
每条都是 **atom（单数据集）+ 官方预处理 `winsorize(ts_backfill(F,120),std=4)` + 两种二阶分组**。

## 6. 使用顺序

```powershell
# 1. 生成（可一次几千条）
.\py.cmd tools\gen_grid.py --tag big2 --region USA --max-fields 60 --min-alpha 1 --max-alpha 20

# 2. 泵式跑（后台，输出重定向到文件）
.\py.cmd tools\run_pool.py pump 20_batches\big2.json --wait 900 --poll 20

# 3. 收指标（可反复跑）
.\py.cmd tools\run_pool.py collect big2
```

> ⚠️ `pump` 的输出在 PowerShell 管道里会被缓冲，**后台跑时用 `Tee-Object` 写日志文件**，
> 否则看不到进度。

---

## 7. 引擎实测吞吐（2026-11-19，wave.py）

| 模式 | 并发 | 实测速率 | 换算日产能 |
|---|---|---:|---:|
| 旧泵（1 请求 × chunk 2） | 2 | 0.5~0.9 条/分钟 | ~1000 |
| wave 引擎 | 3 worker × batch 8 | 6.7 条/分钟（228 条/33.9 分钟） | ~3200 |
| **wave 引擎（官方同款）** | **10 worker × batch 10** | **21.0 条/分钟**（100 条/4.8 分钟） | **~10000** |

⇒ 21 条/分钟意味着**每天 5000 配额约 4 小时跑完**，配额成为唯一瓶颈。

### 7.1 官方 machine_lib 的做法（值得照抄）

`python
load_task_pool(alpha_list, limit_of_children_simulations=10, limit_of_multi_simulations=10)
# ① 先把 10 个 multi-sim 全部 POST 出去（不等结果）
for task in pool: post(task); progress_urls.append(...)
# ② 再统一轮询
for progress in progress_urls: poll(progress)
`

与我们旧模式的差别：**先发满 10 个请求（=100 条并发），再统一收**，槽位全程不空。

### 7.2 一个必须避开的坑

> **多 worker 各自 login() 会触发登录限流**：API rate limit exceeded。
> 修法：**主线程登录一次，所有 worker 共享同一个 client/session**。
> （实测：10 worker 各自登录 → 1 个 worker 认证失败；改为共享后 100 条零错误）

## 8. Quick Mode：批量初筛的官方推荐（2026-11-19 官方邮件）

| 项 | 说明 |
|---|---|
| 设置 | settings.simulationMode = "QUICK" + isualization: false |
| 返回 | 只要核心指标（Sharpe/Fitness/Turnover/Returns/Drawdown/Sub-universe/IS Ladder/Weight） |
| 不做 | **Theme / Competition / 相关性检查**（所以 Quick 出的数不能直接提交） |
| 判定口径 | 按 Regular 标准判 ⇒ 某些本可走 PP 的 alpha 在 Quick 里可能显示 FAIL |
| 用法 | Quick 批量筛 → 出线的用 **FULL** 复测 + 查 PC/SC/Theme |

**官方数字**：本账户日均约 300 次，Grand Master（前 25%）约 4,300 次/天；配额 5000/天不用就是浪费。

**我们的实测**：c_quick（984 条 analyst_consensus VECTOR）4 槽下约 **2.3 条/分钟** ≈ 3,300/天。
