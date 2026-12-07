# 大神模板库（论坛精华梳理）

> 来源：顾问论坛帖 `43499065604247`《10 个超级高效好用的 ARC/GLB 模板》+ `44941181410455`（ATOM PP 模板）。
> 原文在 `30_runs/forum_post_43499065604247.txt`。
> 本文只做**我们能不能用、好不好用**的判断。

---

## 0. 先记住三条硬约束（决定模板能不能用）

| 约束 | 值 | 影响 |
|---|---|---|
| **ATOM** | 只能一个数据集的字段（分组字段豁免） | 混了第二个数据集就不再是 ATOM ⇒ 失去免配额 |
| **PP 算子数** | ≤ 8（`ts_backfill` **不计**） | 模板越长越危险 |
| **当前 PP 主题** | GLB · D1 · **AMER Sharpe > 1** | 提交门槛 |

---

## 1. 十个模板 + 我们的判断

| 模板 | 骨架要点 | 用到的关键算子 | 单字段(ATOM)? | 判断 |
|---|---|---|---|---|
| **F1a** | `ts_decay_exp_window(vector_neut(rank(ts_arg_min(F,T1,T2)), rank(ts_delta(ts_backfill(mdl26_market_cap_u,N),1))),5,0.7)` + `group_neutralize(trade_when(...),subindustry)` | ts_decay_exp_window, vector_neut, ts_arg_min, ts_delta, ts_std_dev, trade_when, group_neutralize | ❌ 混 mdl26 | 强，但**非 ATOM** |
| **F1b** | F1a 的 `ts_arg_max` + `ts_rank` 变体 | ts_arg_max, ts_rank | ❌ | 同上 |
| **F1c** | F1a 去掉外层门控，**只用同一个 FIELD 两次** | ts_decay_exp_window, vector_neut, ts_arg_min, ts_delta | ✅ **ATOM** | ✅ **首选**（已验证 201 可提交） |
| **F2** | `clamp(-jump_decay(F,120,...))` + `group_vector_neut(...)` | clamp, jump_decay, group_vector_neut | ❌ 混 oth176 | 需 jump_decay，优先级低 |
| **F3** | 残差回归管道：`group_median` → `ts_regression` → `vector_neut` → `trade_when` | group_median, ts_regression, signed_power | ❌ 混 mdl26 | 长管道，算子数吃紧 |
| **F4** | model110 三因子相乘 + `group_backfill` | ts_quantile, ts_rank, ts_arg_max, group_backfill | ✅ 若全用 mdl110 字段 | 只适用 model110 |
| **F5** | STAR 盈余惊喜三重排序 | ts_quantile, rank | ✅ | 只适用 star 数据集 |
| **F6** | `ts_rank` 动量切换 + `if_else` + `group_count` | if_else, group_count, is_nan | ❌ 混 close | 逻辑复杂，易错 |
| **F7** | `group_neutralize(vector_neut(ts_median(F,20), ts_median(F,250)), country)` | ts_median/ts_mean, vector_neut, group_neutralize | ✅ **ATOM** | ✅ **首选**（官方 TIPS 001 推荐） |
| **F10** | 多步命名赋值 + `normalize` + `ts_decay_exp_window` | normalize, vec_avg, ts_decay_exp_window | 视字段 | 适合 VECTOR 字段 |

**结论**：真正能吃到「PP + ATOM 免配额」的是 **F1c** 和 **F7**；F4/F5 只在特定数据集可用。
其余模板虽强，但混了第二个数据集 ⇒ 只能走 Regular 或纯 PP（配额受限）。

---

## 2. 两个首选模板（可直接跑）

### F7 · 短期 vs 长期中位正交（官方 TIPS 001）

```
group_neutralize(
    vector_neut(
        ts_median(ts_backfill(FIELD, 60), 20),
        ts_median(ts_backfill(FIELD, 60), 250)
    ),
    country
)
```
- 经济含义：只留「最近相对自身常态的变化」，剔除能被长期水平解释的部分
- 适合：分析师预期、估值模型这类**更新慢**的字段
- 可调：`ts_median`↔`ts_mean`、窗口 20/250、`country`↔`industry`

### F1c · 滚动极小值 + 变化率正交

```
a = ts_decay_exp_window(
        vector_neut(
            rank(ts_arg_min(ts_backfill(FIELD, 60), 120)),
            rank(ts_delta(ts_backfill(FIELD, 2), 1))
        ), 5, factor = 0.6);
a
```
- 经济含义：**距最后一次极小值的天数**（越近越强）与**短期变化**正交，剥掉动量成分
- 不需外部字段 ⇒ ATOM

---

## 3. 数据集清单（原文）

**成熟稳健（竞争激烈，适合验证模板）**
`pv1`(38,948 α) · `model38`(8,699) · `risk70`(7,395) · `model77`(6,921) · `model26`(4,179) · `analyst15`(2,575)

**2026-03 新上线、零使用（抢跑区）**
- Short Interest 族：`global_sl_pred`(256) · `dl_shortinterest_alpha`(342) · `short_cnn_pred`(232) · `dl_short_signals`(297) · `lending_cnn_alpha`(78) · `shortinterest25`(37)
- AI 合成基本面：`ai_funda_synth`(443) · `ai_funda_llm`(263) · `dl_returns_pred`(1092) · `llm_feature_transfer`(502)

> ⚠️ 注意：**PP 主题只认 33 个推荐数据集**。用抢跑区数据虽免费，但不匹配 PP 主题 ⇒ 只能走 Regular。
> 若目标是 PP + ATOM 免配额，必须用 `pv1/model38/model77/model26/analyst15/fundamental23` 这类推荐集。

---

## 4. 我们已实测的算子可用性（2026-11-19）

| 算子 | 状态 |
|---|---|
| `ts_decay_exp_window` `ts_arg_min` `vector_neut` `group_neutralize` `ts_mean` `ts_backfill` | ✅ 201 通过 |
| `signed_power` `zscore` `normalize` `ts_decay_linear` `group_zscore` `ts_rank` `ts_av_diff` `ts_regression` `ts_ir` `ts_quantile` | ✅ 已跑出 alpha |
| `trade_when` `ts_arg_max` `kth_element` `hump` `ts_target_tvr_decay` `ts_median`(待验) | ⚠️ 未跑通，需单独隔离测 |
