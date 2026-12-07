# AI 判断层协议（Smart Machine × WorkBuddy × 每晚复盘）

> 2026-11-23 起。脚本跑量，AI 做判断；**AI 不进每条模拟的循环**，脚本也**从不停下来等 AI**。
> 所有 AI 产出都是文件，脚本每 30 秒读一次。没有 AI 输入时，脚本照默认规则继续跑。
> 正式提交只由用户决定；任何 AI 都不调用提交接口，也不直接改 `state.json`。

目录：`30_runs/smart_<计划名>/ai/`（默认计划名 `usa_d1_smart`）

```
ai/
├── requests/<数据集>.json     脚本写：提前 5 个数据集请求简报（字段、说明、历史）
├── briefs/<数据集>.json       AI 写：数据集简报（节点①）
├── briefs/<数据集>.draft.json smart_ai.py brief 生成的草稿，脚本不读
├── directives.jsonl           AI 写：指令，只追加（节点②③）
└── applied.jsonl              脚本写：每条指令的执行回执
```

工具：`.\py.cmd tools\smart_ai.py {pending|brief|validate|add|review}`。

---

## 节点①：数据集简报（每个数据集一次）

**谁做**：WorkBuddy 空闲时，或白天值班的 AI。先 `pending` 看有哪些请求，再 `brief <数据集>` 生成草稿。
**为什么要 AI**：词干分族会把语义同族认成不同族（`eps_upward_revisions_4w` 和 `eps_revision_magnitude`），
也会把语义不同的字段混成一族。分族决定了加腿和换兄弟字段的选择，直接影响 PC。

```json
{
  "dataset": "fundamental23",
  "author": "WorkBuddy",
  "skip": false, "skip_reason": "",
  "families": {"leverage": ["debt_to_equity", "net_debt"], "liquidity": ["current_ratio", "quick_ratio"]},
  "same_signal": [["leverage", "credit"]],
  "exclude": [{"field": "xxx_model_score", "reason": "model 类（STATE §2）"}],
  "shapes": [{"name": "dev60", "template": "{w}/ts_mean({w},60)-1", "families": ["leverage"]}],
  "notes": "季度更新，换手很难进 15–30%；水平值优先"
}
```

| 键 | 作用 | 脚本怎么用 |
|---|---|---|
| `families` | 按**经济含义**分族 | 换兄弟字段只在同族内选；加腿只加不同族的字段 |
| `same_signal` | 名字不同但测的是同一件事的族 | 这些族之间不互相当腿 |
| `exclude` | model 类、停更、伪影、单位不明 | 不开这个字段，也不拿它当腿 |
| `shapes` | 贴合机制的一阶形态（最多 2 个，`{w}` = `winsorize(ts_backfill(字段,120),std=4)`） | 加在默认 5 个形态后面，一阶就测 |
| `skip` | 整个数据集不值得跑 | 跳过剩余字段 |

写完存成 `<数据集>.json`，运行 `validate`。无效简报脚本只告警一次（`_events.jsonl` 里 `brief_invalid`），按没有简报处理。
**依据要写进 `notes`**：字段说明、更新频率、类别、历史批次，按 WORKFLOW §2 的要求写来源和适用范围。

## 节点②：近失复盘（每条近失种子一次）

**谁做**：WorkBuddy，用它自己的 2 槽（两路合计不超过 8）。
**入口**：`smart_ai.py pending` 的第二部分，或 `30_runs/smart_<计划名>/handoff_seeds.jsonl`
（含最好的 alpha、完整设置、PC、终审卡点）。

做法照旧：先 `GET /alphas/{id}` 读顶层 settings 确认父 Alpha 卡在哪一关，写研究卡（`10_research/`），
批次规格放 `20_batches/`，用 `run_pool.py pump --workers 1 --chunk 2` 或 `wave.py run --workers 1 --batch 2` 跑，
每条只改一个变量、带对照、写死否定条件。**做完把结论写回脚本**：

```powershell
# 每个降 PC 的实验写一条：脚本用它给调法排序，提供 dataset。该库内置调法累计 ≥5 次且未过 PC、平均降幅 <0.01 时，仅保留约 20% 字段试验；其他库照常
.\py.cmd tools\smart_ai.py --author WorkBuddy add "{\"op\":\"lever_result\",\"lever\":\"sibling\",\"dataset\":\"risk70\",\"field\":\"daily_specific_return_component\",\"pc_before\":0.887,\"pc_after\":0.741,\"alpha\":\"xxxxxxxx\",\"note\":\"us470 s2\"}"
# 分组/门控分支的成败
.\py.cmd tools\smart_ai.py add "{\"op\":\"arm_result\",\"arm\":\"group|group_zscore|industry\",\"ok\":true}"
# 这条种子复盘结束
.\py.cmd tools\smart_ai.py add "{\"op\":\"handoff_done\",\"family\":\"f00012\",\"verdict\":\"PC_WALL\",\"note\":\"兄弟字段+STAT 后 0.731，关闭\"}"
```

内置调法名：`sibling`（同族兄弟字段）、`neut_statistical`、`leg`（加不同族的腿）。
WorkBuddy 可以写任意新的调法名（如 `cap_bucket_sector`），会进复盘表；内置调法之外的名字只记录，不自动启用。

## 节点③：每晚复盘（每天一次）

**谁做**：晚上值班的 AI（Codex / DeepSeek / WorkBuddy 任一，在 COLLAB §6 记一笔谁做的）。

1. `smart_ai.py review` 生成 `40_analysis/smart_review_<日期>.md`（只陈列证据：按数据集结论、PC 调法实测、分支命中率、近失、待写简报、黑名单建议、指令回执）。
2. AI 读完，在第 8 节写「决定 / 依据 / 指令」，再逐条 `add`。
3. 更新 `STATE.md` 第 0 节，台账照常。

| op | 字段 | 效果 |
|---|---|---|
| `exclude_field` | field, reason | 本计划不再开这个字段；排队中的作业撤掉，在跑的家族结案 |
| `skip_dataset` | dataset, reason | 跳过该数据集剩余字段 |
| `prioritize_dataset` | dataset | 把该数据集未开字段插到队首 |
| `inject` | dataset, field, exprs[≤6], settings?, extra_fields?, note | AI 设计的实验直接以 FULL 进确认阶段，之后走同一条 PC→调整→终审流水线 |
| `disable_lever` / `enable_lever` | lever | 全局手动关停／强制启用某个调法（`enable` 可覆盖该库的自动降频） |
| `lever_result` | lever, pc_before, pc_after, … | 见节点② |
| `arm_result` | arm, ok, n? | 见节点② |
| `handoff_done` | family, verdict, note | 近失种子复盘结束 |
| `pause` / `resume` | — | 暂停新投递（在途照收）/ 恢复 |
| `slots` | value | 主脚本槽位上限，不能超过启动时的 `--slots` |

**不做的事**：不改 `foundation/blacklist.txt`（黑名单建议由用户确认）；不改冻结的 `plan.json`（换顺序用 `prioritize_dataset`，大改就新建计划名）；不提交。

## 节奏建议

| 时间 | 谁 | 做什么 |
|---|---|---|
| 白天 | WorkBuddy | 先清 `pending` 里的简报请求（脚本会提前 5 个数据集请求），再做近失复盘 |
| 晚上 | 值班 AI | `review` → 写决定 → `add` 指令 → 更新 STATE |
| 早上接班 | 任一 | 读 `applied.jsonl` 确认指令都执行了，读 `candidates.md` 给用户 |


## 交 WorkBuddy 优化的队列（2026-11-24，用户在面板里挑）

文件 `30_runs/workbuddy_queue.jsonl`（只追加，后写的覆盖先写的）。用户在面板「候选与近失 → 交 WorkBuddy 优化」或任何表格的「+交WB」加入，可附备注。
和 `handoff_seeds.jsonl`（主回测器终审只差一点、自动交出的近失种子）并列，**用户手动交的优先**。

WorkBuddy 每次开工：
1. `.\py.cmd tools\wb_queue.py list` 看待处理 / 处理中；挑一条 `take <alpha>`（面板显示「处理中」，用户不能移除）。
2. 先读父 alpha 卡在哪一关（`tools/read_candidates.py <alpha>`：sub / 2Y / ladder / PC / SC / 逐年）。QUICK 的先用 FULL 重跑。
3. 单变量对照，2 槽内。主回测器已经会的（decay 阶梯、STATISTICAL、窗口邻档、同族兄弟字段、UCB 分组/门控、一条不同族的腿）不必重复；
   重点做规则做不到的：看字段含义找**另一维度**的腿、去掉拖累某一年的腿、换数据口径（每股 / 每资产 / 同比）、判断该不该放弃。
4. 写回：`done <alpha> --result "改了什么、各项读数、下一步" --best <最好的新 alpha> --children <这次跑的全部 alpha>`；
   放弃用 `drop <alpha> --result "原因"`。有 PC 前后读数的同时 `smart_ai.py add` 一条 `lever_result`（带 dataset）。
5. 只回测与核验，**提交由用户决定**。
