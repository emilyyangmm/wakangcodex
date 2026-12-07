# -*- coding: utf-8 -*-
"""只读核验：一次读出候选 alpha 的平台检查、逐年 Sharpe、PC、SC。不投递模拟、不提交。

为什么要这个
    很多候选只有 Sharpe/Fitness，从来没读过 sub-universe / 2Y / PC，
    「差在哪一关」不清楚就没法定调优方向（WORKFLOW §4：先查父 Alpha 卡在哪一关）。

用法（项目根目录）
    .\\py.cmd tools\\read_candidates.py                      # 读内置的 2 条试跑名单
    .\\py.cmd tools\\read_candidates.py 0mPJ981G npaGpnwd     # 读指定 alpha
结果
    终端打印 + 40_analysis/candidate_checks_<日期>.md（可直接贴回对话）
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tools"))
from brain_client import BrainClient  # noqa: E402
import pc_read  # noqa: E402

API = "https://api.worldquantbrain.com"

# 试跑用的 2 条：两条都有已知读数，可以拿来核对脚本读得对不对
#   0mPJ981G  四腿组合，WorkBuddy 读过 PC 0.6955、2Y 1.45 未过
#   zqdkg1VX  用户 11-24 在网页上看到 sub-universe 1.24 < 1.56 FAIL
# 平时请在面板「常用 → 核验候选」里手动填 alpha id，或在命令行后面跟 id。
DEFAULT = {
    "试跑（有已知读数可核对）": ["0mPJ981G", "zqdkg1VX"],
}
# 2026-11-24 上午整理的 18 条，留作参考：
# OLD_DEFAULT = {
#     "四腿基本面分数（us453/us475，PC 已过）": ["0mPJ981G", "P05Vq1kM", "78YP86p1",
#                                            "npaGpnwd", "1YW3Y52R", "d5aJ5neJ", "gJaNJz5J"],
#     "现金流稳定性 _2/_3 零占用字段（us451，PC/sub 未读）": ["zqdnxkjV", "bla1mr1M", "RRewO7an",
#                                                    "qM7JR8aj", "A1x8pr8w", "RRewgMOz", "YPaoVd3W"],
#     "pv20 open_to_close 无择时门（us472/us473，PC 未读）": ["vRAE0OEa", "mLaGOYG9", "RReOXR5o", "omajZgwE"],
# }
SHOW = ("LOW_SHARPE", "LOW_FITNESS", "LOW_SUB_UNIVERSE_SHARPE", "LOW_2Y_SHARPE", "IS_LADDER_SHARPE",
        "CONCENTRATED_WEIGHT", "LOW_TURNOVER", "HIGH_TURNOVER", "MATCHES_THEMES",
        # ASI / Power Pool（2026-11-25）
        "LOW_ASI_JPN_SHARPE", "LOW_ROBUST_UNIVERSE_SHARPE.WITH_RATIO", "LOW_ROBUST_UNIVERSE_RETURNS",
        "LOW_INVESTABILITY_CONSTRAINED_SHARPE", "POWER_POOL_CORRELATION")


def get_ready(c, url, tries=20):
    for i in range(tries):
        r = c._request("GET", url)
        ra = r.headers.get("Retry-After")
        if ra:
            time.sleep(max(min(float(ra), 20.0), 2.0 + i))
            continue
        if r.status_code == 200 and (r.text or "").strip():
            try:
                return r.json()
            except ValueError:
                return None
        if r.status_code == 401:
            c.login()
            continue
        if r.status_code != 200:
            return None
        time.sleep(5)
    return None


def column(payload, name):
    props = [p.get("name") for p in ((payload or {}).get("schema") or {}).get("properties") or []]
    return props.index(name) if name in props else None


def read_sc(c, aid, tries=20):
    data = get_ready(c, f"{API}/alphas/{aid}/correlations/self", tries=tries)
    if not data:
        return None
    if data.get("max") is not None:
        return float(data["max"])
    ci = column(data, "correlation")
    vals = [r[ci] for r in data.get("records") or [] if ci is not None and len(r) > ci and r[ci] is not None]
    return max(vals) if vals else None


def read_one(c, aid):
    d = get_ready(c, f"{API}/alphas/{aid}") or {}
    m = d.get("is") or {}
    checks = {x.get("name"): x for x in m.get("checks") or []}
    y = get_ready(c, f"{API}/alphas/{aid}/recordsets/yearly-stats") or {}
    yi, si = column(y, "year"), column(y, "sharpe")
    yearly = [(r[yi], r[si]) for r in y.get("records") or []] if yi is not None and si is not None else []
    mode = ((d.get("settings") or {}).get("simulationMode") or "").upper()
    quick = mode != "FULL"          # QUICK 没有提交检查；PC/SC 只少等一会儿，读到也只作参考
    return {"alpha": aid, "mode": mode or None,
            "settings": {k: (d.get("settings") or {}).get(k) for k in ("neutralization", "decay", "universe")},
            "sharpe": m.get("sharpe"), "fitness": m.get("fitness"), "turnover": m.get("turnover"),
            "margin_bp": round((m.get("margin") or 0) * 1e4, 2),
            "checks": {k: (checks[k].get("result"), checks[k].get("value"), checks[k].get("limit"))
                       for k in SHOW if k in checks},
            "yearly": yearly[-4:], "pc": pc_read.read_pc(c, aid, tries=10 if quick else 40),
            "sc": read_sc(c, aid, tries=8 if quick else 20),
            "code": ((d.get("regular") or {}).get("code") or "")[:220]}


def fmt_check(v):
    res, val, lim = v
    if val is None:
        return res or "-"
    return f"{res} {val}/{lim}" if lim is not None else f"{res} {val}"


def corr_word(v):
    if v is None:
        return "未出（平台还没算完，过一会儿再读）"
    return f"{v:.4f}  {'✓ 不超过 0.70' if v <= 0.70 else '✗ 超过 0.70'}"


def check_word(v):
    res, val, lim = v
    if val is None:
        return res if res and res != "-" else "-（平台没给这项）"
    return f"{res} {val}（要求 ≥{lim}）" if lim is not None else f"{res} {val}"


def labeled(aid, r):
    """终端 / 面板里看的竖排格式：每行一个指标，带名字。"""
    ch, st = r["checks"], r["settings"]
    tvr = (r["turnover"] or 0) * 100
    rows = [
        ("设置（中性化 / decay / 模式）", f"{st.get('neutralization')} / decay {st.get('decay')} / {r['mode']}"),
        ("Sharpe", f"{r['sharpe']}（提交线 1.58）"),
        ("Fitness", f"{r['fitness']}（提交线 1.0）"),
        ("换手 Turnover", f"{tvr:.1f}%（主题 15%~30%{'，在带内' if 15 <= tvr <= 30 else '，不在带内'}）"),
        ("Margin", f"{r['margin_bp']} bp"),
        ("Sub-universe Sharpe", check_word(ch.get("LOW_SUB_UNIVERSE_SHARPE", ("-", None, None)))),
        ("近两年 Sharpe（2Y）", check_word(ch.get("LOW_2Y_SHARPE", ("-", None, None)))),
        ("IS Ladder Sharpe", check_word(ch.get("IS_LADDER_SHARPE", ("-", None, None)))),
        ("PC 生产相关", corr_word(r["pc"])),
        ("SC 自相关", corr_word(r["sc"])),
        ("逐年 Sharpe（最近 4 年）", "  ".join(f"{yr}: {sh}" for yr, sh in r["yearly"]) or "-"),
    ]
    if st.get("region") == "ASI" or any("JPN" in k or "ROBUST" in k for k in ch):   # ASI / Power Pool 专项
        rows += [
            ("日本稳健性 JPN Sharpe", check_word(ch.get("LOW_ASI_JPN_SHARPE", ("-", None, None)))),
            ("Robust 宇宙 Sharpe", check_word(ch.get("LOW_ROBUST_UNIVERSE_SHARPE.WITH_RATIO", ("-", None, None)))),
            ("Robust 宇宙收益", check_word(ch.get("LOW_ROBUST_UNIVERSE_RETURNS", ("-", None, None)))),
            ("可投资约束 Sharpe", check_word(ch.get("LOW_INVESTABILITY_CONSTRAINED_SHARPE", ("-", None, None)))),
            ("Power Pool 池内相关", check_word(ch.get("POWER_POOL_CORRELATION", ("-", None, None)))),
        ]
    width = lambda t: sum(2 if ord(ch) > 0x2E7F else 1 for ch in t)   # 中文按两格算，才能对齐
    if r["mode"] != "FULL":
        rows.insert(0, ("⚠ 回测模式", f"{r['mode'] or '未知'}：一阶快速回测，只有基本指标，没有 sub/2Y/ladder 等提交检查，"
                                       "也不能直接提交；PC/SC 即使读到也只作参考。要核验请先用 FULL 重跑"))
    w = max(width(k) for k, _ in rows)
    return "\n".join([f"━━ {aid} ━━"] + [f"  {k}{' ' * (w - width(k))}  {v}" for k, v in rows]) + "\n"


def main(argv=None):
    args = list(argv if argv is not None else sys.argv[1:])
    groups = {"指定": args} if args else DEFAULT
    c = BrainClient()
    c.login()
    lines = [f"# 候选核验 {datetime.now():%Y-%m-%d %H:%M}", "",
             "只读：平台检查 + 逐年 Sharpe（最近 4 年）+ PC + SC。sub 门槛约 0.432×Sharpe（STATE §0）。", ""]
    print("只读核验：平台检查 + 逐年 Sharpe + PC + SC。不提交、不占回测槽。PC/SC 没算过的要等平台现算。\n")
    for title, ids in groups.items():
        print(f"【{title}】{len(ids)} 条：{' '.join(ids)}\n", flush=True)
        lines += [f"## {title}", "",
                  "| alpha | 设置（中性化/decay/模式） | Sharpe | Fitness | 换手 | Margin (bp) | Sub-universe Sharpe | 近两年 Sharpe (2Y) | IS Ladder | PC 生产相关 | SC 自相关 | 逐年 Sharpe |",
                  "|---|---|---:|---:|---:|---:|---|---|---|---:|---:|---|"]
        for aid in ids:
            try:
                r = read_one(c, aid)
            except Exception as e:  # noqa: BLE001
                lines.append(f"| `{aid}` | 读取失败 {type(e).__name__} |||||||||||")
                print(f"━━ {aid} ━━\n  读取失败：{type(e).__name__} {e}\n", flush=True)
                continue
            ch = r["checks"]
            s = r["settings"]
            row = (f"| `{aid}` | {s.get('neutralization')}/d{s.get('decay')}/{r['mode']} | {r['sharpe']} | {r['fitness']} | "
                   f"{(r['turnover'] or 0) * 100:.1f}% | {r['margin_bp']} | "
                   f"{fmt_check(ch.get('LOW_SUB_UNIVERSE_SHARPE', ('-', None, None)))} | "
                   f"{fmt_check(ch.get('LOW_2Y_SHARPE', ('-', None, None)))} | "
                   f"{fmt_check(ch.get('IS_LADDER_SHARPE', ('-', None, None)))} | "
                   f"{r['pc'] if r['pc'] is not None else '未出'} | {r['sc'] if r['sc'] is not None else '未出'} | "
                   + " ".join(f"{yr}:{sh}" for yr, sh in r["yearly"]) + " |")
            lines.append(row)
            if any("JPN" in k or "ROBUST" in k for k in ch):
                lines.append("|  ↳ ASI | " + "；".join(f"{k} {fmt_check(ch[k])}" for k in (
                    "LOW_ASI_JPN_SHARPE", "LOW_ROBUST_UNIVERSE_SHARPE.WITH_RATIO", "LOW_ROBUST_UNIVERSE_RETURNS",
                    "POWER_POOL_CORRELATION") if k in ch) + " |||||||||||")
            print(labeled(aid, r), flush=True)
        lines.append("")
    out = ROOT / "40_analysis" / f"candidate_checks_{datetime.now():%Y%m%d_%H%M}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"表格版（可贴回对话）：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
