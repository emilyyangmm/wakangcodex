# -*- coding: utf-8 -*-
"""把面板待办队列里每条 alpha 的平台精确卡点拉下来（只读 GET，不耗模拟额度）。

输出 30_runs/_wbq_checks.json：{alpha: {sh, fit, tvr, margin, dd, pc, sc, fails:[{name,value,limit}], warn:[...]}}
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lib"))
os.chdir(ROOT)

from lib.brain_client import BrainClient  # noqa: E402
import wb_queue  # noqa: E402

OUT = "30_runs/_wbq_checks.json"


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def main():
    items = wb_queue.state()
    todo = [a for a, v in items.items() if v["status"] in ("todo", "doing")]
    print("待办 %d 条" % len(todo))

    old = {}
    if os.path.exists(OUT):
        old = json.load(open(OUT, encoding="utf-8"))

    c = BrainClient()
    c.login()
    print("登录 OK")

    for i, aid in enumerate(todo, 1):
        if aid in old and old[aid].get("ok"):
            continue
        rec = {"ok": False}
        for attempt in range(3):
            try:
                d = c.get_alpha_details(aid)
                rec = parse(d)
                rec["ok"] = True
                break
            except Exception as exc:  # noqa: BLE001
                rec["err"] = "%s: %s" % (type(exc).__name__, exc)
                time.sleep(3)
        old[aid] = rec
        json.dump(old, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        f = rec.get("fails") or []
        print("%2d/%d %s sh=%s fit=%s tvr=%s margin=%s pc=%s sc=%s fails=%s" % (
            i, len(todo), aid, rec.get("sh"), rec.get("fit"), rec.get("tvr"),
            rec.get("margin"), rec.get("pc"), rec.get("sc"),
            ",".join(x["name"] for x in f) or "-"))
    print("写入", OUT)


def parse(d):
    is_ = d.get("is") or {}
    checks = is_.get("checks") or []
    if isinstance(checks, dict):
        checks = list(checks.values())
    fails, warn = [], []
    pc = sc = None
    for ck in checks:
        if not isinstance(ck, dict):
            continue
        name = ck.get("name")
        res = ck.get("result")
        val, lim = num(ck.get("value")), num(ck.get("limit"))
        if name == "PROD_CORRELATION":
            pc = val
        elif name == "SELF_CORRELATION":
            sc = val
        if res == "FAIL":
            fails.append({"name": name, "value": val, "limit": lim, "limit_type": ck.get("limit_type")})
        elif res == "WARNING":
            warn.append({"name": name, "value": val, "limit": lim})
    return {"ok": False, "sh": num(is_.get("sharpe")), "fit": num(is_.get("fitness")),
            "tvr": num(is_.get("turnover")),
            "margin": (num(is_.get("margin")) or 0) * 10000 or None,
            "dd": num(is_.get("drawdown")), "ret": num(is_.get("returns")),
            "long": is_.get("longCount"), "short": is_.get("shortCount"),
            "pc": pc, "sc": sc, "fails": fails, "warn": warn,
            "expr": (d.get("regular") or {}).get("code") or d.get("code") or ""}


if __name__ == "__main__":
    main()
