# -*- coding: utf-8 -*-
"""ra_tune_030 —— 缩股票池救 zqdkg1VX 的 sub-universe。

现状（`zqdkg1VX`，FULL 实测）
    Sh 3.61 / Fit 2.24 / tvr 27.08% / margin 7.71bp
    LOW_SUB_UNIVERSE_SHARPE **FAIL 1.24 / 1.56**（比值 0.343，需要 0.433）
    IS_LADDER PASS 2.28 / CLUSTER_TEST **PASS 2.40**（这条很难得）
    PC PENDING
    decay 16 / STATISTICAL / trunc 0.12 / TOP3000

表达式已经是 2 腿：
    reverse(group_rank(ts_mean(ts_delta(last_trade_price_30m_pre_close_2,1),3),subindustry))
      + 0.5*(group_rank(ts_delta(vec_avg(size_factor_3),3),subindustry)-0.5)
第二腿 size_factor_3 已经是「规模」方向，sub 仍只有 1.24 —— 说明第一腿的小盘依赖太强。

为什么先试缩池而不是加腿
    `last_trade_price_30m_pre_close_2` 是「收盘前 30 分钟最后成交价」，微结构字段，
    大盘股收盘前价格平滑、小盘股跳动大，所以信号天然偏小盘。
    加腿是稀释，缩池是**直接换掉问题本身**：只在大票里选，小盘依赖就消失了。
    成本也低 —— 只改一个 settings，表达式不动。

已浮现的规律（三条实测）
| alpha | Sharpe | sub 值 | 比值 | 结果 |
|---|---:|---:|---:|---|
| YPaoVd3W | 3.83 | 0.95 | 0.248 | FAIL |
| zqdkg1VX | 3.61 | 1.24 | 0.343 | FAIL |
| LLKQdd82 | 1.73 | 0.89 | 0.514 | PASS |
| 9qlnn9Qo | 1.91 | 1.08 | 0.565 | PASS |
⇒ **Sharpe 越高，sub 比值越低**。3.5 以上的单字段几乎都过不了 0.433，
因为它们的高 Sharpe 本身就来自小盘。要过门，Sharpe 落到 2 附近才有戏。

两条设计（各自独立批次，因为 universe 不同不能放同一数组）
    ra_tune_030  TOP1000
    ra_tune_031  TOP500

判定：
- TOP1000 或 TOP500 上 Sharpe ≥2.2 且 sub 比值 ≥0.433 ⇒ 直接读 PC，有戏就交。
- 缩池后 Sharpe 掉到 2 以下 ⇒ 信号只活在小盘，判死，不再试同族。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

EXPR = ("reverse(group_rank(ts_mean(ts_delta(last_trade_price_30m_pre_close_2,1),3),subindustry))"
        " + 0.5 * (group_rank(ts_delta(vec_avg(size_factor_3),3),subindustry) - 0.5)")

BASE = {
    "instrumentType": "EQUITY",
    "region": "USA",
    "universe": "TOP3000",
    "delay": 1,
    "decay": 16,
    "neutralization": "STATISTICAL",
    "truncation": 0.12,
    "pasteurization": "ON",
    "unitHandling": "VERIFY",
    "nanHandling": "ON",
    "maxTrade": "OFF",
    "maxPosition": "OFF",
    "language": "FASTEXPR",
    "visualization": False,
    "startDate": "2014-01-01",
    "endDate": "2023-12-31",
    "simulationMode": "FULL",
}

NOTE = (
    "【缩股票池救 zqdkg1VX 的 sub-universe】\n\n"
    "zqdkg1VX：Sh 3.61 / Fit 2.24 / tvr 27.08% / margin 7.71bp\n"
    "LOW_SUB_UNIVERSE **FAIL 1.24 / 1.56**（比值 0.343，需要 0.433）\n"
    "IS_LADDER PASS 2.28 / CLUSTER_TEST **PASS 2.40** / PC PENDING\n\n"
    "第一腿是「收盘前 30 分钟最后成交价」—— 微结构字段，大盘股收盘前价格平滑、\n"
    "小盘股跳动大，所以信号天然偏小盘。第二腿 size_factor_3 已经在补规模方向，sub 仍 1.24。\n"
    "所以不改表达式，直接缩池：只在大票里选，小盘依赖消失。\n\n"
    "**规律（四条实测）**：Sharpe 越高，sub 比值越低 ——\n"
    "YPaoVd3W 3.83→0.248 / zqdkg1VX 3.61→0.343 / LLKQdd82 1.73→0.514 / 9qlnn9Qo 1.91→0.565。\n"
    "3.5 以上的单字段几乎都过不了 0.433，因为高 Sharpe 本身就来自小盘。\n\n"
    "判定：缩池后 Sharpe ≥2.2 且比值 ≥0.433 ⇒ 读 PC，有戏就交；"
    "Sharpe 掉破 2 ⇒ 信号只活在小盘，判死。"
)


def make(tag: str, universe: str, out: str) -> None:
    spec = {
        "tag": tag,
        "note": NOTE + f"\n\n本批 universe = **{universe}**，表达式与设置其余项与 zqdkg1VX 逐键一致。",
        "settings": dict(BASE, universe=universe),
        "cases": [{"tag": f"{tag}_main", "expr": EXPR,
                   "note": f"原表达式，universe {universe}"}],
    }
    p = ROOT / "20_batches" / out
    p.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {p.name}  universe={universe}  len={len(EXPR)}")


def main() -> int:
    make("ra_tune_030", "TOP1000", "ra_tune_030.json")
    make("ra_tune_031", "TOP500", "ra_tune_031.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
