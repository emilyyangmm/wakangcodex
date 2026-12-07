# -*- coding: utf-8 -*-
"""已提交 alpha 的「撞车地图」：列出每条已提交 alpha 用了哪些字段，供两边避免 SC 相撞。

为什么需要
    SC（自相关）是跟自己**已提交**的 alpha 比。若新 alpha 用了同族字段 + 同款结构，
    SC 很容易 >0.7（我们已多次踩到：eff8 族被 GrmA3j6J 堵死）。

产出
    1. `50_delivery/submitted_map.md`  人读：每条已提交 alpha 的 region / Sharpe / 字段 / 表达式
    2. `foundation/used_fields.txt`    机器读：已用字段清单（生成器可据此避开）

用法
    python tools/submitted_map.py
    python tools/submitted_map.py --include-os   # 连 OS 阶段一起
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402

API = "https://api.worldquantbrain.com"


def operator_names() -> set[str]:
    p = ROOT / "foundation" / "operators.json"
    if not p.exists():
        return set()
    return {o["name"] for o in json.loads(p.read_text(encoding="utf-8"))}


def fields_in(code: str, ops: set[str]) -> list[str]:
    """从表达式提取字段名：字母开头的标识符，排除算子名与关键字。"""
    toks = set(re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\b", code or ""))
    kw = {"true", "false", "nan", "inf", "and", "or", "not", "if", "else"}
    return sorted(t for t in toks if t not in ops and t not in kw)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--include-os", action="store_true")
    a = ap.parse_args()

    c = BrainClient(); c.login()
    target = "OS" if a.include_os else "ACTIVE"
    rows, off = [], 0
    while True:
        r = c.get(f"{API}/users/self/alphas",
                  params={"limit": 100, "offset": off, "status": target})
        if r.status_code != 200:
            break
        page = r.json().get("results", [])
        if not page:
            break
        rows += page
        off += 100
        if len(page) < 100:
            break
    print(f"{target} alpha: {len(rows)}")

    ops = operator_names()
    recs = []
    for x in rows:
        d = c.get(f"{API}/alphas/{x['id']}")
        if d.status_code != 200:
            continue
        j = d.json()
        code = (j.get("regular") or {}).get("code", "")
        isd = j.get("is") or {}
        s = j.get("settings") or {}
        recs.append({
            "alpha": x["id"],
            "region": s.get("region"),
            "universe": s.get("universe"),
            "neutralization": s.get("neutralization"),
            "decay": s.get("decay"),
            "sharpe": isd.get("sharpe"),
            "fitness": isd.get("fitness"),
            "turnover": isd.get("turnover"),
            "code": code,
            "fields": fields_in(code, ops),
        })

    recs.sort(key=lambda r: -(r.get("sharpe") or 0))
    used = sorted({f for r in recs for f in r["fields"]})

    (ROOT / "foundation" / "used_fields.txt").write_text(
        "# 已提交 alpha 用过的字段（生成器可用来自动避开 SC 撞车）\n" + "\n".join(used),
        encoding="utf-8")

    lines = [
        "# 已提交 Alpha 撞车地图",
        "",
        f"> 生成时间自动填充；来源 `{target}` 阶段，共 **{len(recs)}** 条。",
        "> **用法**：新 alpha 若与下表某条的「字段 + 结构」高度重合，SC 大概率 >0.7。",
        "",
        f"## 已用字段（{len(used)} 个）",
        "",
        "```",
        "、".join(used[:200]) + ("…" if len(used) > 200 else ""),
        "```",
        "",
        "## 逐条清单（按 Sharpe 降序）",
        "",
        "| alpha | 地区 | 池 | 中性化 | Sharpe | 字段 |",
        "|---|---|---|---|---:|---|",
    ]
    for r in recs:
        flds = ", ".join(f"`{f}`" for f in r["fields"][:6])
        lines.append(f"| `{r['alpha']}` | {r['region']} | {r['universe']} | "
                     f"{r['neutralization']} | {r['sharpe']} | {flds} |")
    lines += ["", "## 表达式全文（便于对照结构）", ""]
    for r in recs:
        lines.append(f"**`{r['alpha']}`** ({r['region']}, sh={r['sharpe']})")
        lines.append("")
        lines.append("```")
        lines.append(r["code"])
        lines.append("```")
        lines.append("")

    out = ROOT / "50_delivery" / "submitted_map.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"→ {out}")
    print(f"→ {ROOT / 'foundation' / 'used_fields.txt'}（{len(used)} 个字段）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
