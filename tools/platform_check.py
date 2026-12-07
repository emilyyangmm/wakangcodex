# -*- coding: utf-8 -*-
"""联网查重（第一版：**只读提示**，不做自动跳过）。

三种记账状态（全部只做提示，不改队列/分母/完成状态）
    hit        精确命中：作业键完全相同 + 本阶段指标完整 ⇒ 附 Alpha ID 与核验范围
    absent     近期窗口内未命中 ⇒ 注明查了几天、几页
    unverified 查询失败 / 数据不全 / 平台补默认值无法逐项核对 ⇒ 标「未核验」

为什么不自动复用
    run.py 只比较表达式字符串，不能作为跳过依据；
    平台侧设置可能被补默认值，若无法与本地配置逐项核对，误判会**永久漏测**。
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tools"))
from jobkey import UnparseableExpression, job_key  # noqa: E402

API = "https://api.worldquantbrain.com"
KEEP_FIELDS = ("sharpe", "fitness")


def _page_url(offset: int) -> str:
    """不带日期过滤（平台不接受 now-Nd 语法），按 -dateCreated 翻页、本地截止。"""
    return (f"{API}/users/self/alphas?limit=100&offset={offset}"
            f"&order=-dateCreated&type!=SUPER")


def lookup(client, keys: set[str], days: int = 30, max_pages: int = 20) -> dict[str, dict]:
    """返回 {作业键: 状态}。**任何异常都不影响跑批**，统一标 unverified。"""
    out: dict[str, dict] = {}
    if not keys:
        return out

    if client is None:
        for k in keys:
            out[k] = {"state": "unverified", "reason": "无可用客户端"}
        return out

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    seen, pages, reached_end, error = set(), 0, False, None
    for page in range(max_pages):
        try:
            r = client.get(_page_url(page * 100))
            if r.status_code != 200:
                error = f"http {r.status_code}"
                break
            rows = (r.json() or {}).get("results") or []
        except Exception as e:  # noqa: BLE001
            error = f"{type(e).__name__}: {e}"
            break
        pages += 1
        if not rows:
            reached_end = True
            break
        oldest = None
        for a in rows:
            dc = a.get("dateCreated")
            if dc:
                try:
                    oldest = datetime.fromisoformat(dc.replace("Z", "+00:00"))
                except Exception:  # noqa: BLE001
                    pass
            aid = a.get("id")
            code = (a.get("regular") or {}).get("code")
            st = a.get("settings") or {}
            isd = a.get("is") or {}
            if not (aid and code and st):
                continue
            try:
                k = job_key(code, st, "REGULAR")
            except UnparseableExpression:
                continue
            if k in keys and k not in seen:
                seen.add(k)
                out[k] = {"state": "hit", "alpha": aid,
                          "sharpe": isd.get("sharpe"), "fitness": isd.get("fitness"),
                          "days": days, "pages": pages}
        if oldest is not None and oldest < cutoff:
            reached_end = True          # 已翻到窗口之外
            break
        if len(rows) < 100:
            reached_end = True
            break

    missing = keys - set(out)
    for k in missing:
        if error:
            out[k] = {"state": "unverified", "reason": error, "days": days, "pages": pages}
        elif reached_end:
            out[k] = {"state": "absent", "days": days, "pages": pages,
                      "reason": f"近 {days} 天共 {pages} 页未命中"}
        else:
            out[k] = {"state": "unverified", "days": days, "pages": pages,
                      "reason": f"仅翻到 {max_pages} 页，窗口未走完"}
    return out


def summarize(hints: dict[str, dict]) -> dict:
    n_hit = sum(1 for v in hints.values() if v["state"] == "hit")
    n_abs = sum(1 for v in hints.values() if v["state"] == "absent")
    n_un = sum(1 for v in hints.values() if v["state"] == "unverified")
    return {"hit": n_hit, "absent": n_abs, "unverified": n_un}


def format_line(key: str, info: dict) -> str:
    st = info["state"]
    if st == "hit":
        return (f"平台已有同键 Alpha {info.get('alpha')}"
                f"（sharpe={info.get('sharpe')}, fitness={info.get('fitness')}；"
                f"核验范围 近{info.get('days')}天/{info.get('pages')}页）")
    if st == "absent":
        return f"平台近期未命中（{info.get('reason')}）"
    return f"平台查重未核验（{info.get('reason')}）"
