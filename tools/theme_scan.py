# -*- coding: utf-8 -*-
"""查 USA 有哪些 theme（dataset 级别 theme=true），以及 theme 名称/描述。

BRAIN 的 dataset 有 theme 标记：`GET /data-sets?theme=true`。
PP（Power Pool）主题就是从这里来的，所以先看 USA 到底有没有。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"

REGIONS = ["USA", "GLB", "EUR", "ASI", "CHN"]
UNIV = {"USA": "TOP3000", "GLB": "TOP3000", "EUR": "TOP2500",
        "ASI": "MINVOL1M", "CHN": "TOP2000U"}


def main() -> None:
    c = BrainClient()
    s = c.s
    for region in REGIONS:
        url = (f"{API}/data-sets?instrumentType=EQUITY&region={region}"
               f"&delay=1&universe={UNIV[region]}&theme=true&limit=50")
        r = s.get(url)
        if r.status_code != 200:
            print(f"[{region}] HTTP {r.status_code}: {r.text[:200]}")
            continue
        js = r.json()
        res = js.get("results") or []
        cnt = js.get("count")
        print(f"\n===== {region}  theme=true 数据集 count={cnt} 返回={len(res)} =====")
        if res:
            print("  样例字段:", list(res[0].keys()))
        for d in res:
            print(f"  {d.get('id'):<28} {d.get('name')}")
            for k in ("theme", "themes", "category", "subcategory", "fieldCount",
                      "pyramidMultiplier", "alphaCount"):
                if k in d:
                    v = d[k]
                    print(f"      {k} = {json.dumps(v, ensure_ascii=False)[:400]}")


if __name__ == "__main__":
    main()
