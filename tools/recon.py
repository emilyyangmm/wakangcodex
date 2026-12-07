# -*- coding: utf-8 -*-
"""只读侦察：登录、看配额、看有没有在跑的模拟、看主题推荐数据集是否可用。

不发模拟、不写任何东西。用途：动手前确认"现在能不能跑"。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from brain_client import BRAIN, BrainClient  # noqa: E402

THEME_DATASETS = [
    "cre_exposure_model", "equity_forum_data", "news_sentiment_nlp", "event_relation",
    "news_sentiment_dl", "other546", "earnings_risk", "forward_beta_risk",
    "finnews_nlp_scores", "other250", "other545", "insider_feats", "board_network",
    "event_stock_model", "other623", "forum_sentiment", "price_signal_dl",
    "model140", "model313", "other635",
]


def main() -> int:
    c = BrainClient()
    c.login()
    print(f"✅ 登录成功 user_id={c.user_id}")

    # ── 顾问概况（配额/相关性/字段使用量）──────────────────────────
    r = c.get(f"{BRAIN}/users/self/consultant")
    if r.status_code == 200:
        j = r.json()
        keys = ["level", "meanProdCorrelation", "dataFieldsUsed", "weightFactor",
                "valueFactor", "totalRank", "status"]
        print("\n[顾问概况]")
        for k in keys:
            if k in j:
                print(f"  {k:<22}{j[k]}")
        print(f"  (其余键: {[k for k in j if k not in keys][:8]})")
    else:
        print(f"⚠️ consultant {r.status_code}: {r.text[:120]}")

    # ── 已提交/活跃 alpha 数 ────────────────────────────────────────
    for scope in ("ACTIVE", "UNSUBMITTED"):
        r = c.get(f"{BRAIN}/users/self/alphas", params={"limit": 50, "status": scope})
        if r.status_code == 200:
            j = r.json()
            print(f"\n[{scope}] count={j.get('count')} 取回 {len(j.get('results', []))} 条")
        else:
            print(f"⚠️ alphas/{scope} {r.status_code}")

    # ── 主题推荐数据集是否在 USA/D1/TOP3000 可用 ───────────────────
    ds_list = c.get_datasets("USA", "TOP3000", 1, limit=50)
    ds = {d["id"]: d for d in ds_list}
    print(f"\n[data-sets] USA/D1/TOP3000 共 {len(ds)} 个数据集")
    print(f"  {'dataset':<26}{'字段数':>7}{'alpha数':>9}{'pm':>6}  主题推荐")
    ok = 0
    for name in THEME_DATASETS:
        d = ds.get(name)
        if not d:
            print(f"  {name:<26}{'—':>7}{'—':>9}{'—':>6}  ❌ 未授权")
        else:
            ok += 1
            print(f"  {name:<26}{d.get('fieldCount', '?'):>7}{d.get('alphaCount', '?'):>9}"
                  f"{(d.get('pyramidMultiplier') or 0):>6.2f}  ✅")
    print(f"  ⇒ 主题推荐 {len(THEME_DATASETS)} 个里有 {ok} 个可直接用")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
