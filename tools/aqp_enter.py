# -*- coding: utf-8 -*-
"""AQP202611 参赛：给 3 条 USA alpha 追加标签，并在原描述**后面追加**假设与否定条件。

设计取舍
    · 原有 description 已有 Idea / Rationale 结构，**不覆盖**（覆盖会丢信息）
    · 只在末尾追加 Hypothesis + Falsification 两段（评分看的是"假设质量"）
    · 平台 description 似乎有 2000 字符上限，超了就先裁旧文再追加
    · tags 只追加 AQP202611，不覆盖原有标签

用法
    python tools/aqp_enter.py --dry-run
    python tools/aqp_enter.py
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"
TAG = "AQP202611"
MAXLEN = 2000

ADD = {
    "LL5poX0L": (
        "\n\nHypothesis: information arrives out of sync across sessions. A change in the "
        "London-session risk state leads the repricing of US intraday quotes, so within the "
        "US session the pre-close quote dispersion of the affected names keeps adjusting; "
        "combining the slow change in risk state with the reverse of the fast quote-noise "
        "change captures that lag.\n"
        "Falsification: if the 2024+ Sharpe falls below 1.0, or production correlation rises "
        "above 0.7, the lag story is rejected."
    ),
    "ZYmlY66j": (
        "\n\nHypothesis: information diffuses at different speeds. Model predictions of the next "
        "earnings surprise and of fund flows carry fundamental and behavioural information; when "
        "both deviate from analysts' own skew the market has not merged them yet, and price "
        "corrects later.\n"
        "Falsification: pairwise correlation among the three legs >0.7 (same signal relabelled), "
        "or 2024+ Sharpe <1.0, rejects this."
    ),
    "9qWlgoEx": "",   # 描述已满 2000 字符且已含 Idea/假设，只加标签不改编
}


def fit(old: str, add: str) -> str:
    """优先保住旧文：放不下时先裁要追加的文字，再考虑裁旧文。"""
    if not add:
        return old
    room = MAXLEN - len(old)
    if len(add) <= room:
        return old + add
    # 先尝试把追加段裁到句子边界
    trimmed = add[:room]
    cut = trimmed.rfind(". ")
    if cut > 150:
        return old + trimmed[: cut + 1]
    # 实在放不下才裁旧文
    return old[: MAXLEN - len(add) - 3].rstrip() + "..." + add


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sleep", type=float, default=5.0)
    a = ap.parse_args(argv)

    c = BrainClient(); c.login()
    out = []
    for i, aid in enumerate(ADD, 1):
        r = c.get(f"{API}/alphas/{aid}")
        if r.status_code != 200:
            print(f"[{i}/3] {aid} 读取失败 {r.status_code}")
            continue
        d = r.json()
        old_tags = d.get("tags") or []
        old_desc = ((d.get("regular") or {}).get("description") or "")
        new_tags = old_tags if TAG in old_tags else old_tags + [TAG]
        new_desc = fit(old_desc, ADD[aid])
        print(f"[{i}/3] {aid}")
        print(f"   tags {old_tags} -> {new_tags}")
        print(f"   desc {len(old_desc)} -> {len(new_desc)} 字符"
              + ("（已截断旧文）" if len(old_desc) + len(ADD[aid]) > MAXLEN else ""))
        if a.dry_run:
            out.append((aid, "DRY", new_tags, len(new_desc)))
            continue

        w = c._request("PATCH", f"{API}/alphas/{aid}",
                       json={"tags": new_tags, "regular": {"description": new_desc}})
        print(f"   PATCH HTTP {w.status_code}" + ("" if w.status_code < 300 else f" {w.text[:160]}"))
        time.sleep(a.sleep)

        v = c.get(f"{API}/alphas/{aid}")
        if v.status_code == 200:
            vd = v.json()
            vt = vd.get("tags") or []
            vdesc = ((vd.get("regular") or {}).get("description") or "")
            ok = TAG in vt and "Hypothesis" in vdesc and "Falsification" in vdesc
            print(f"   回读 tags={vt} desc={len(vdesc)} => {'OK' if ok else 'MISMATCH'}")
            out.append((aid, "OK" if ok else "MISMATCH", vt, len(vdesc)))
        else:
            out.append((aid, f"回读 {v.status_code}", [], 0))
        time.sleep(a.sleep)

    print("\n=== 汇总 ===")
    for aid, st, tags, dl in out:
        print(f"  {aid:<10}{st:<10}{','.join(tags):<52}desc {dl}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
