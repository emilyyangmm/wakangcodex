# 工具与 API 总表（唯一索引）

> **为什么有这份文件**：知识曾经散在 `README` / `COLLAB` / `lessons` / `STATE` / 各脚本 docstring 五个地方，
> 结果每轮都要重新摸一遍、反复犯同样的错。**这份是唯一入口，做完事请更新它。**
>
> 维护规则：新增工具 → 加一行；发现某个端点有坑 → 写进 §3；不删别人的行。

---

## 1. 决策树：我现在该用哪个工具

```
动手前确认环境        → recon.py
找字段                → fresh_fields / u0_scan / pc_map / query
生成批次              → gen_grid / gen_free / gen_ra_pairs / gen_glb_fresh
批次预检（不花配额）  → leg_guard.py
执行                  → run.py（单批） / run_pool.py pump（长跑、可续）
收结果                → run_pool.py collect / collect.py
体检（不排队）        → vitals.py（PC+SC 一次出）/ pc_read / local_sc
跨区一致性            → sign_check.py
组合（SA）            → run_super.py + sa_desc2.py
交付描述              → pp_desc.py / aqp_enter.py
算子多样性自查        → op_coverage.py / six_dim.py
```

---

## 2. 工具总表

### 2.1 侦察 / 勘探（不发模拟）

| 工具 | 作用 |
|---|---|
| `recon.py` | 只读侦察：登录、配额、有没有在跑的模拟、主题推荐数据集是否可用 |
| **`forum_fetch.py`** | **抓顾问论坛帖子**（Zendesk）：需把 `_zendesk_shared_session` + `cf_clearance` 写进 `.forum_cookie` |
| **`forum_index.py`** | **论坛本地全文检索**（SQLite FTS5，2586 帖 / 51MB）：`--q "关键词"` 搜索、`--show <id>` 看全文、`--build` 重建 |
| `fresh_fields.py` | 找「新上架 + 少人用」的字段（按 dateCreated 分金矿/死字段） |
| `u0_scan.py` | 找 `u` 小 && `alphas` 少的字段，按金字塔倍数排序 |
| `pc_map.py` | 用已 ACTIVE 的 alpha 反查**哪个数据集在生产池里已经拥挤** |
| `theme_scan.py` | 查 USA 有哪些 dataset 级 theme（`/data-sets?theme=true`） |
| `query.py` | 本地字段库/算子库/门槛查询 |
| `field_stats.py` / `search_fields.py` / `recent_fields.py` | 字段统计 / 搜索 / 按时间列新字段 |
| `mine_active.py` | 从已 ACTIVE 的 alpha 反查「什么信号能过 IS_LADDER」 |
| `harvest.py` | 从「已模拟但未提交」的存量里回收候选（零成本） |

### 2.2 生成批次

| 工具 | 作用 |
|---|---|
| `gen_grid.py` | 从字段库生成网格（全局排序，**注意会挤在单数据集**） |
| `gen_glb_fresh.py` | GLB 专用：每个数据集各取 k 个最冷字段（避免挤在一起） |
| `gen_free.py` | **只挑 `alphas=0`（免费）字段**，分组只用 PV1 支撑字段 |
| `gen_ra_pairs.py` | **RA 配对**：同一批字段同时生成各区批次 + 共享清单 `50_delivery/ra_pairs.json` |
| `_build_*.py` | 历史批次构造器（atom / ppac / risk70 / sweep…），可作模板参考 |

### 2.3 预检 & 执行

| 工具 | 作用 |
|---|---|
| `leg_guard.py` | 批次预检：字段存在性、类型、同腿撞车、算子数/字段数 |
| `run.py` | 单批执行：预检 → 提交 → 收数 → 通道判定（含研究卡闸门） |
| **`run_pool.py`** | **长跑主力**：`pump`（多 worker 泵，429 退避 + SSL 重试）、`submit`（一次性并发）、`collect`（收指标） |
| `ra_run.py` | 跑 RA 批（`REGION_AGNOSTIC`），**必须逐条发，不能数组** |
| `ra_read.py` | 读 RA 父 + 各区子节点，复现「Regional Child Alphas」表 |
| `ra_fields.py` | RA 候选字段辅助 |

### 2.4 体检：相关性（**不排 /check 队列**）

| 工具 | 作用 |
|---|---|
| **`vitals.py`** | **一条命令出 PC + SELF_CORRELATION**，直连 `/correlations/prod` 与自相关免费端点 |
| `pc_read.py` | 只读 PC：`GET /alphas/{id}/correlations/prod` → 顶层 `max`；带 202/空 body 退避 |
| `local_sc.py` | 本地自相关：候选 vs **已提交池**，逐日 PnL 的 Pearson 相关（偏差 ≤0.002） |
| `sc_local.py` / `sc_region.py` | 自相关的其他实现/分区版本 |
| `subu.py` | 批量读 Sub-universe Sharpe 与门槛，算比值 |
| `check_one.py` | 一条 alpha 的全套检查项 + PC 最高区间 |
| `final_check.py` / `_verdict.py` | 交付前终检 / 三通道判定 |

### 2.5 组合（SA）与交付

| 工具 | 作用 |
|---|---|
| `run_super.py` | 造 SuperAlpha（支持 `--selection-file` / `--combo` / `--chunk`） |
| `sa_describe.py` / `sa_desc2.py` | 补 combo / selection 描述（平台要求各 ≥100 字符） |
| `pp_desc.py` | 给 PPAC 候选补 Power Pool 描述（≥100 字符） |
| `aqp_enter.py` / `aqp_pick.py` | AQP 比赛打标签 / 选候选 |
| `osmosis_*.py`（apply/audit/fix/portfolio/weights） | Osmosis 点数分配与审计 |

### 2.6 元工具（自省 / 维护）

| 工具 | 作用 |
|---|---|
| `op_coverage.py` | 算子覆盖率：已用/未用（六维的 `Operators used`） |
| `six_dim.py` | 六维自查：算子数、字段数、账户级覆盖 |
| `state.py` | 统一状态 + 事件流（`_state.json` / `_events.jsonl` / `pending_submit.json`） |
| `build_foundation.py` / `import_field_meta.py` | 重建字段库 / 导入字段元数据 |
| `sign_check.py` | **跨区符号一致性**：CONSISTENT+ / MIXED，判定字段能否跟 USA 做 RA |

---

## 3. API 备忘（含坑）

### 3.1 端点

| 端点 | 返回 | 坑 |
|---|---|---|
| `GET /users/self/alphas?limit&offset&order` | alpha 列表（含 `is` 指标、`settings`、`type`） | `is` 里的 checks 是**旧快照**，别当最终判定 |
| `GET /alphas/{id}` | 全量：`regular.code`、`settings`、`is`、`os`、`parent`、`type` | 父 RA 的 `is` 只有 `checks`，**没有指标** |
| `GET /alphas/{id}/check` | 实时检查项（权威） | 常返回 **200 但 body 为空**（还在算）；要退避重试 |
| `GET /alphas/{id}/correlations/prod` | 直方图 + **顶层 `max` = PC** | 首次常 `202 + Retry-After`；或 200 空 body；`max` 才是 PC |
| `GET /alphas/{id}/recordsets/pnl` | 累计 PnL（date, pnl） | **必须先差分**成日收益再算相关 |
| `POST /simulations` | 提交；返回 `id`（父） | **单条不能带数组**；multi-sim 至少 2 条 |
| `GET /simulations/{id}` | `{status, children[]}` | **子模拟才有 `alpha`** |
| `GET /operators` | 算子表 | 本项目直接读本地 `foundation/operators.json`（103 个）更稳 |
| `GET /data-fields` | 字段（`type=MATRIX/VECTOR/GROUP/UNIVERSE`） | 无 `EVENT` 类型；VECTOR 需 `vec_*` 解包 |

### 3.2 硬限制

| 限制 | 值 | 证据 |
|---|---|---|
| 并发槽 | **8**；**GLB 每条占 2 槽** | 官方公告 2026-11-18 |
| 单请求子模拟数 | 2 ~ 10 | 实测 8×8=64 并发未 429 |
| 单条提交 | **不能带数组** | 400 `Multi-simulations require multiple simulations` |
| `alphas=0` 字段 | 模拟**不占** 5000 配额 | 官方公告；名单锁定至 2026-12-06 |
| PV1 支撑字段 | 与 alphas=0 同用仍免费 | currency/country/exchange/sector/industry/subindustry/market/split/adjfactor |
| RA 模拟 | `type=REGION_AGNOSTIC` + `region=ALL` | `region=ALL` 配 REGULAR → 400 |
| RA 子 alpha | `RA_CHILD` **不可提交** | 只能交 `RA_PARENT` |

### 3.3 已踩过的坑（按出现频率）

1. **把空 body 当失败** → `/check` 和 `/correlations/prod` 都会 200 空 body，要退避重试而不是判死
2. **把子模拟当 alpha** → multi-sim 的 `children` 才是 sim id，还要再取一次才有 `alpha`
3. **PC 读成直方图区间** → 应读顶层 `max`
4. **SC 算错** → 只比**已提交**的 alpha、只取**最近 4 年**、PnL 要**差分**
5. **表达式括号内赋值** → 整批 CANCELLED
6. **`%s` 未格式化** → preflight 报「未声明字段」
7. **Heuristic 杀进程** → 曾误杀自己的泵（用 job id，不要按时间筛 python 进程）

---

## 4. 维护约定

- 新增工具 → 在 §2 对应分组加一行（名字 + 一句话）
- 发现新坑 → 加进 §3.3
- 每次批次结束 → 顺手确认本文件是否还准

8. **itals.py 没有网络重试**（2026-11-18 实测：SSL/RemoteDisconnected 直接崩）
   → 长跑或网络抖动时改用 pc_read.py（自带 202/空 body 退避）或 local_sc.py

9. **一个非法表达式会让整个 multi-sim 批次全灭**（2026-11-18 实测）
   例：kth_element(F,5) 少一个参数（正确是 kth_element(x,d,k)）→ 同批的 2 条全部丢失。
   ⇒ 提交前必须逐条校验算子签名（foundation/operators.json 里有 definition）。
10. **--chunk 1 不可用**：multi-sim 至少 2 条，chunk=1 会 400
   ⇒ 想单独测一条，必须配一条「安全表达式」凑成 2 条。

12. **字段可用性与 universe 绑定**：同一字段在 TOP3000 存在，在 TOP1000/TOP500 可能
    unknown variable。换池前必须先用该 universe 查一次 /data-fields。
13. **multi-sim 是全有或全无**：一批里只要有 1 条表达式非法（字段不存在、算子签名错），
    **整批全部 ERROR**，其余合法的也不会产出 alpha。
    ⇒ 换 universe / 换字段的首批，务必 --batch 2 小批验证。

## 5. 台账类工具（2026-11-19 新增）

| 工具 | 作用 | 产出 |
|---|---|---|
| submitted_map.py | 已提交 alpha 的**撞车地图**（SC 会撞谁） | 50_delivery/submitted_map.md、foundation/used_fields.txt |
| `traversed_map.py` | **已遍历字段台账**（1,439 字段 / **1,580 个维度组合** / 8,766 记录） | 50_delivery/traversed_map.md、foundation/traversed_fields.txt、foundation/traversed_index.tsv |
| **`coverage_map.py`** | **遍历覆盖率地图**：可用字段 vs 已触达，<5% 禁止下「没信号」结论 | foundation/coverage_map.md |
| `coverage.py` | 单批次覆盖验收：HAS_RESULTS / COMPLETE / CONCLUDABLE 三个判断 | 终端 |
| **`pool_progress.py`** | **一阶优先池遍历进度**：池子还剩多少字段没跑，按数据集列待跑量（借用 gen_sweet_stage1 的选池逻辑，避免口径漂移） | 终端 |
| wave.py | 三段式引擎：produce / run / mutate | 30_runs/wave_<tag>/ |

> ⚠️ `traversed_index.tsv` 的 region/universe/delay 三列在 2026-11-20 前是**硬编码空串**，
> 导致「在 A 区碰过」与「在 B 区筛过」无法区分。已修，现按维度组合统计。

## 6. 2026-11-20 新增（官方对齐 + 实证）

| 工具 | 作用 | 相关文档 |
|---|---|---|
| stage1.py | 默认按 USA × 单个地区取交集，USA alphaCount 1～2，按上架日期从新到旧，在 USA 快筛（5 条/字段）；--partner-region EUR/ASI/GLB，默认 EUR；可交后再试配对地区| foundation/official_machine.md |
| sweet_spot.py | 按 alphaCount 分桶反算命中率（2,204 条实测）| foundation/field_selection.md |
| funnel.py | 漏斗：基础关 → 本地 SC → 待查 PC 名单 | — |
| nalyze_batch.py | 单批次实时分析（只读，不占槽位）| — |
| monitor.py | 每 200 条自动跑漏斗，写 30_runs/analysis.md | — |
| quick_sc.py | 汇总所有 Quick 出线并算本地 SC | — |

**甜点区结论（实证）**：alphaCount **11~20** 命中率 15.9% 最高；3~5 最差 0.8%。详见 foundation/field_selection.md。

## 7. 2026-11-23 新增：Smart Machine（主回测器）

| 工具 | 作用 | 相关文档 |
|---|---|---|
| **`smart_machine.py`** | **主回测器**：滚动补槽投递、回执对账（404/超时查 BRAIN 历史）、FULL 确认后立刻读 PC、终审读 PC/SC/逐年/硬项。`--build` 预览，`--run --slots 6` 正式跑，`--status` 看进度 | 40_analysis/smart_machine_20261123.md |
| `smart_policy.py` | 判定层（纯函数）：种子挑选、PC 分档、修补、单变量变体、UCB 分支选择、终审 | 同上 |
| `tests/test_smart_machine.py` | 假平台全链路回归（404、429、崩溃重启、PC 杠杆、伪影、AI 简报与指令） | — |
| **`smart_watchdog.py`** | **守护**：主脚本退出 30 秒后重启；主脚本活着但心跳超过 10 分钟没更新 ⇒ 确认是同一个 python 进程后结束并重启（1 小时最多 3 次，超过只告警）。运行期间阻止系统空闲睡眠（屏幕可关，`--no-keep-awake` 关闭），检测到睡眠/挂起会记 `watchdog_gap` 并给主脚本 10 分钟宽限。`--check` 只读自检。启动：`.\py.cmd -u tools\smart_watchdog.py --slots 6`。合盖、按电源键、手动睡眠仍会睡 | 30_runs/smart_usa_d1_smart/watchdog.log、ALERT.txt |
| **`smart_ai.py`** | **AI 侧工具**：`pending` 待写简报与待复盘种子；`brief <数据集>` 生成简报草稿；`validate`；`add '<指令JSON>'`；`review` 生成每晚复盘草稿 | foundation/ai_loop.md |

> `overnight_machine.py` / `alpha_machine.py` 停用但保留；`machine_runner.collect` 已补 404 处理，
> 仅供 smart_machine 启动时收旧回执用。


## 7.x 回测面板 tools/panel.py（2026-11-24）

`.\py.cmd -u tools\panel.py --open`（或双击根目录「启动面板.bat」）→ http://127.0.0.1:8766 ，只监听本机。
- 运行状态：守护/主脚本 PID 与心跳、在途/槽位、今日投递、最近回执、计划进度、48 小时吞吐（标出守护记录的睡眠）、结论分布、事件流、ALERT。
- 一键开关：启动 = 拉起 smart_watchdog（新窗口，槽位 1~6，已在跑就拒绝）；暂停/继续 = 写 ai/directives.jsonl；停止 = 核对 python 身份后结束守护再结束主脚本（在途照跑，下次启动对账）。POST 需页面令牌。
- 候选与近失：candidates.jsonl、handoff_seeds.jsonl、最近 N 天过 1.58/1.0 的（剔除伪影 |Sh|>5 或 |Fit|>4、黑名单、默认隐藏 model 类），PC 取 _pc*.log 与 checks.jsonl。
- 回测结果：wave_sm_* 每条回执；测过的字段：wave_* + 20_batches/30_runs 批次 + traversed_index.tsv 汇成字段台账（多腿组合不记到单字段）；数据集：已测/目录、种子、简报状态。
- 常用：--status、smart_ai pending/validate/review、守护自检、read_candidates（连 BRAIN 只读）；常看文件；命令复制。
- 关掉面板不影响回测。面板从不提交。


## 7.y 本地相关性 tools/local_corr.py（2026-11-24）
- SC 可精确本地算：已提交（OS）同地区 alpha 的日收益（累计 PnL 差分、近 4 年）与目标的最大相关。缓存 `30_runs/_pnl_cache.json`（与 local_sc.py 共用）、`_submitted_meta.json`。
- PC 只能估计：参照组 = 已读到 PC 的 alpha（_pc*.log、checks.jsonl、_pc_map_cache.json）。下界 ρc−√((1−ρ²)(1−c²)) > 0.70 ⇒ 必过不了；近邻/加权近邻给估计值。**不代替平台读数**，先 `validate-pc` 看误差。
- 回测器 `--sc-mode auto`（默认）：本地 SC 未验证前影子对比（`smart_<name>/sc_compare.jsonl`，决策用平台）；`validate-sc` 或影子对比 ≥5 条最大差 ≤0.03 ⇒ 写 `30_runs/_local_sc_validated.json`，终审改用本地，每 5 次仍读一次平台核对，差 >0.03 自动撤销；本地算不出（PnL 拿不到、有已提交 PnL 缺失）就回退平台。
- 命令：build / sc / validate-sc / refs --fetch / pc-est / validate-pc；面板「常用」里有对比与验证两个按钮。
