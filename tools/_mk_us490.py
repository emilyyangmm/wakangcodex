# -*- coding: utf-8 -*-
"""生成 us490_a：global_seasonal_model 的净看涨概率（四区共享、零用户）。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

settings = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 4, "neutralization": "STATISTICAL", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    "simulationMode": "FULL",
}


def spread(q4, q0):
    """净看涨概率 = 最高分位概率 - 最低分位概率。"""
    return (f"group_rank(winsorize(ts_backfill({q4},120),std=4)"
            f" - winsorize(ts_backfill({q0},120),std=4),sector)")


note = """【global_seasonal_model：净看涨概率（四区共享、零用户）】

## 1. 为什么选这个数据集
四区（USA/EUR/ASI/GLB）全覆盖的数据集只有 19 个，回测器覆盖了 10 个。
未覆盖的 9 个里 `global_seasonal_model` 最大：**292 个四区字段、97 个零用户**。
回测器的 2,412 字段计划里它是 **0 个** ⇒ 不撞车。

## 2. 数据集是什么
未来收益分位数的**概率预测模型**输出，按场景分族：
- `opt_cal_*`：calendar 场景（日历效应）
- `opt_regime_*`：市场状态场景
- `opt_event_*`：事件场景
- `opt_monthqtr_*`：月/季度场景
- `daily_pricevol_*`：价量场景
每个场景给出 quantile0~4 的概率（0=最差收益分位，4=最好）。

## 3. 信号设计
净看涨概率 = `quantile4_prob - quantile0_prob`
= 模型认为「未来 20 天收益落在最高分位」的概率 减去「落在最低分位」的概率。

这是模型对未来的**方向性信心**，与基本面、动量、反转都不同源。
`opt_cal_20d_return_quantile{0,4}_prob` 两字段 USA 均 0~1 用户、覆盖 1.00。

可被反驳的断言：若两个场景的 Sharpe 都 < 1.0，
则该模型输出在 USA 没有可用的方向性信息，关闭 global_seasonal_model。

## 4. 用例（USA 单区一阶，decay 4 / STATISTICAL / trunc 0.08）
| tag | 场景 |
|---|---|
| s3_cal | opt_cal_20d（日历） |
| s4_regime | opt_regime_20d（市场状态） |

## 5. 判定
- Sharpe >= 1.58 且 Fit >= 1.0 ⇒ 读 PC；< 0.70 直接可交。
- Sharpe 1.0~1.58 ⇒ 加腿/换场景再调；四区共享，做 RA 收益更大。
- < 1.0 ⇒ 关闭该数据集。

## 6. 否定条件
1. 两条 Sharpe 都 < 1.0 ⇒ 关闭，不扫其余 290 个字段。
2. 不在同一场景上连续换窗口超过 2 轮。"""

batch = {
    "tag": "us490_a",
    "note": note,
    "settings": settings,
    "cases": [
        {"tag": "s3_cal", "expr": spread(
            "opt_cal_20d_return_quantile4_prob", "opt_cal_20d_return_quantile0_prob")},
        {"tag": "s4_regime", "expr": spread(
            "opt_regime_20d_return_quantile4_prob", "opt_regime_20d_return_quantile0_prob")},
    ],
}
out = ROOT / "20_batches" / "us490_a.json"
out.write_text(json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
print("OK  us490_a")
for c in batch["cases"]:
    print(" ", c["tag"], "|", c["expr"][:150])
