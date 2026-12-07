# -*- coding: utf-8 -*-
"""交 WorkBuddy 优化的 alpha 队列（用户在面板里挑，WorkBuddy 用 2 槽定向调优）。

为什么有这个
    主回测器只会按规则调：decay、中性化、窗口、同族兄弟字段、分组/门控、加一条不同族的腿。
    看字段含义找另一维度的腿、诊断哪一年拖了 2Y、判断该不该放弃，这些要 AI 来做。
    主回测器（smart_machine._auto_handoff）把「调了很久仍没过终审」的自动写进来（by=machine，备注里写明卡点）；
    用户也可以在面板里点「+交WB」补充。

文件
    30_runs/workbuddy_queue.jsonl   只追加，一行一个事件，后写的覆盖先写的：
      {"op": "add",    "alpha": "zqdkg1VX", "note": "sub 1.24 差一点", "by": "user"}
      {"op": "status", "alpha": "zqdkg1VX", "status": "doing", "by": "workbuddy"}
      {"op": "status", "alpha": "zqdkg1VX", "status": "done", "result": "换 STATISTICAL 后 sub 1.61，PC 0.66",
       "best": "XXXXXXXX", "children": ["...", "..."], "by": "workbuddy"}
      {"op": "remove", "alpha": "zqdkg1VX", "by": "user"}
    状态：todo（待处理）→ doing（处理中）→ done（完成）/ dropped（放弃）

WorkBuddy 的用法（项目根目录）
    .\\py.cmd tools\\wb_queue.py list                 # 待处理 + 处理中
    .\\py.cmd tools\\wb_queue.py take <alpha>         # 开始处理
    .\\py.cmd tools\\wb_queue.py done <alpha> --result "结论" [--best <新 alpha>] [--children a b c]
    .\\py.cmd tools\\wb_queue.py drop <alpha> --result "为什么放弃"
用户也可以
    .\\py.cmd tools\\wb_queue.py add <alpha> ... [--note "想让它怎么调"]
纪律：WorkBuddy 最多 2 槽；QUICK 的 alpha 先用 FULL 重跑再调；只回测与核验，提交由用户决定。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "30_runs" / "workbuddy_queue.jsonl"
ALPHA = re.compile(r"^[A-Za-z0-9]{8}$")
STATUSES = ("todo", "doing", "done", "dropped")
LABEL = {"todo": "待处理", "doing": "处理中", "done": "完成", "dropped": "放弃"}


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_events(path=QUEUE):
    out = []
    if not Path(path).exists():
        return out
    bad = 0
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                bad += 1          # 不再静默：坏行会让人以为事件丢了
                continue
    if bad:
        print(f"[warn] {Path(path).name} 有 {bad} 行无法解析（多半是上次写入被打断），已跳过",
              file=sys.stderr)
    return out


def state(path=QUEUE):
    """{alpha: {alpha, status, note, added, updated, result, best, children, by}}，按加入顺序。"""
    items = {}
    for e in read_events(path):
        aid = e.get("alpha")
        if not aid:
            continue
        op = e.get("op")
        if op == "add":
            old = items.get(aid)
            if old and old["status"] in ("todo", "doing"):
                if e.get("note"):
                    old["note"] = e["note"]
                continue
            if old and old["status"] in ("done", "dropped"):
                # 🔴 2026-11-28 修（Claude 审查）：已经出过结论的 alpha 被机器再 add 一次，
                # 原来会把状态重置成 todo、结论清空 —— 自动交接反复触发时就会反复返工。
                # 现在保留结论，只更新备注。
                if e.get("note"):
                    old["note"] = e["note"]
                continue
            items[aid] = {"alpha": aid, "status": "todo", "note": e.get("note") or "", "added": e.get("ts"),
                          "updated": e.get("ts"), "result": "", "best": None, "children": [],
                          "by": e.get("by") or "user",
                          **{k: e.get(k) for k in ("family", "dataset", "field", "verdict", "full_runs",
                                                   "expr", "plan", "blockers", "goal", "tried", "before")
                             if e.get(k) is not None}}
        elif op == "remove":
            items.pop(aid, None)
        elif op == "status" and aid in items and e.get("status") in STATUSES:
            it = items[aid]
            it.update(status=e["status"], updated=e.get("ts"))
            for k in ("result", "best", "children"):
                if e.get(k):
                    it[k] = e[k]
            if e.get("by"):
                it["worker"] = e["by"]
        elif op == "verdict":
            # 🔴 2026-11-28 新增：由【机器】写的判分事件，WorkBuddy 不许自己打分。
            # WorkBuddy done 时只交 best（它调出来的最好的 alpha id）和一段叙述；
            # 机器拿 best 重读 /check、PC、SC，用同一套 final_verdict 算出 after，
            # 再和 before 比 ⇒ SUCCESS / PARTIAL / NO_PROGRESS / GAVE_UP。
            # 这样「成功没有」是客观读数，不是 AI 的自评。
            it = items.get(aid)
            if it is None:
                print(f"[warn] verdict 事件指向队列里没有的 {aid}，已忽略", file=sys.stderr)
                continue
            # 字段名用 judge 避开 add 事件里已有的 verdict（那是个 verdict 字符串，
            # 指的是「机器为什么把它交出来」：NEAR/FINAL_FAIL/…，含义完全不同）。
            it["judge"] = e.get("judge")
            it["judged_best"] = e.get("judged_best") or e.get("best")
            it["before"] = e.get("before")
            it["after"] = e.get("after")
            it["scored_at"] = e.get("ts")
        elif op == "status" and aid not in items:
            # 指向不在队列里的 alpha：原来静默忽略，查问题时看不到任何痕迹
            print(f"[warn] status 事件指向队列里没有的 {aid}（{e.get('status')}），已忽略",
                  file=sys.stderr)
    return items


MAX_DOING = 2       # 用户定的纪律：WorkBuddy 同时最多 2 槽


def _lock(handle):
    """对已打开的文件句柄加排它锁（Windows: msvcrt，POSIX: fcntl）。"""
    try:
        import msvcrt
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        return "msvcrt"
    except (ImportError, OSError):
        pass
    try:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        return "fcntl"
    except (ImportError, OSError):
        return None


def _unlock(handle, kind):
    try:
        if kind == "msvcrt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        elif kind == "fcntl":
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except (ImportError, OSError):
        pass


def append(event, path=QUEUE):
    aid = event.get("alpha")
    if not aid or not ALPHA.match(aid):
        raise ValueError(f"不像 alpha id：{aid}")
    if event.get("op") == "status" and event.get("status") not in STATUSES:
        raise ValueError(f"状态只能是 {STATUSES}")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"ts": now(), **event}, ensure_ascii=False) + "\n"
    # 🔴 2026-11-28 修（Claude 审查）：原来无锁追加。两件事会同时坏：
    #   ① 两个进程同时写 ⇒ 行交错，两条事件一起变成坏行；
    #   ② 上次写入被中断、文件末尾没换行 ⇒ 新事件粘在上一行尾部，那条也解析失败。
    # 现在：加排它锁 + 写前补换行。
    with path.open("a+", encoding="utf-8") as f:
        kind = _lock(f)
        try:
            f.seek(0, 2)
            if f.tell() > 0:
                f.seek(f.tell() - 1)
                if f.read(1) != "\n":
                    f.write("\n")          # 补换行，避免和残行粘连
            f.write(line)
            f.flush()
        finally:
            _unlock(f, kind)


def add(ids, note="", by="user", path=QUEUE):
    ids = list(dict.fromkeys(i.strip() for i in ids if i and i.strip()))
    bad = [i for i in ids if not ALPHA.match(i)]
    if bad:
        raise ValueError(f"不像 alpha id：{' '.join(bad[:5])}")
    for aid in ids:
        append({"op": "add", "alpha": aid, "note": note, "by": by}, path)
    return ids


def remove(aid, by="user", path=QUEUE):
    append({"op": "remove", "alpha": aid, "by": by}, path)


def judge(before, after):
    """机器判分：把「调前 / 调后」两组读数折成结论。WorkBuddy 不许自己写这个。

    🔴 2026-11-28 用户实践订正：**PC 极难读，只有点 check 且其他检查全过时才给值**。
    所以判分不能把「读到 PC」当必经环节，否则 WorkBuddy 的验收会永远挂在 AWAIT_PC 上。
    改成两档：
        第一档（机器能确定，不依赖 PC）：硬项零 FAIL + 本地 SC≤0.70 + FULL + 族内唯一
                  ⇒ READY_PC   「其他都过了，等你 check 时读 PC」
        第二档（有 PC 读数时）：PC≤0.70 也满足 ⇒ SUCCESS；否则按改善幅度给 PARTIAL。

    before / after 形如
        {"sh": 1.74, "fit": 2.03, "pc": 0.94, "fails": [...], "sc": 0.41, "mode": "FULL"}
    返回：SUCCESS / READY_PC / PARTIAL / NO_PROGRESS / GAVE_UP / AWAIT_PC
    """
    if not after or after.get("sh") is None:
        return "GAVE_UP"
    before = before or {}
    b_fails = set(before.get("fails") or [])
    a_fails = set(after.get("fails") or [])
    pc, sc = after.get("pc"), after.get("sc")
    # ── 第一档：硬项全清 + SC 干净（PC 未知也算调到位）──────────────────────
    # 注意 SC 缺失时不算「干净」：SC 本地能算，真算不出来说明有问题。
    sc_ok = sc is not None and sc <= 0.70
    if not a_fails and sc_ok:
        if pc is None:
            return "READY_PC"                     # 只差 PC，等 check 时读
        return "SUCCESS" if pc <= 0.70 else "PARTIAL"   # PC 读到但超线 ⇒ 只算部分
    # ── 第二档：还有 FAIL，看有没有减少 ────────────────────────────────
    if len(a_fails) < len(b_fails):
        # FAIL 减少已经算改善；但如果硬项全清了却没 SC，那就是「差最后一步读数」，单独标
        if not a_fails and not sc_ok:
            return "AWAIT_PC"
        return "PARTIAL"
    b_pc = before.get("pc")
    if pc is not None and b_pc is not None and b_pc - pc >= 0.05:
        b_sh, a_sh = before.get("sh"), after.get("sh")
        if not b_sh or a_sh is None or a_sh >= b_sh * 0.90:
            return "PARTIAL"
    return "NO_PROGRESS"


def judge_label(code):
    return {"SUCCESS": "成功", "READY_PC": "待读 PC", "PARTIAL": "部分改善",
            "NO_PROGRESS": "无进展", "GAVE_UP": "放弃", "AWAIT_PC": "待读 SC"}.get(code or "", code or "")


def record_verdict(aid, best, before, after, result="", by="machine", path=QUEUE):
    """机器写完判分后调用：写一条 op=verdict 事件。"""
    ev = {"op": "verdict", "alpha": aid, "best": best, "judge": judge(before, after),
          "before": before, "after": after, "by": by, "judged_best": best}
    if result:
        ev["result"] = result
    append(ev, path)
    return ev["judge"]


def set_status(aid, status, result="", best=None, children=None, by="workbuddy", path=QUEUE):
    items = state(path)
    if aid not in items:
        raise ValueError(f"{aid} 不在队列里")
    if status == "doing":
        # 🔴 2026-11-28 修（Claude 审查）：「最多 2 槽」原来只写在文档里，代码完全不拦。
        doing = [a for a, it in items.items() if it["status"] == "doing" and a != aid]
        if len(doing) >= MAX_DOING:
            raise ValueError(f"已有 {len(doing)} 条在处理中（{', '.join(doing)}），"
                             f"上限 {MAX_DOING}；先把其中一条 done/drop 再来领 {aid}")
        if items[aid]["status"] == "doing":
            return                      # 已经是处理中，别重复写事件
    ev = {"op": "status", "alpha": aid, "status": status, "by": by}
    if result:
        ev["result"] = result
    if best:
        ev["best"] = best
    if children:
        ev["children"] = list(children)
    append(ev, path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list", help="列出队列（默认只看待处理和处理中）")
    p.add_argument("--all", action="store_true")
    p = sub.add_parser("add")
    p.add_argument("ids", nargs="+")
    p.add_argument("--note", default="")
    p.add_argument("--by", default="user")
    p = sub.add_parser("take")
    p.add_argument("alpha")
    for name in ("done", "drop"):
        p = sub.add_parser(name)
        p.add_argument("alpha")
        p.add_argument("--result", required=True, help="结论：改了什么、结果如何、下一步")
        p.add_argument("--best", help="调出来最好的新 alpha")
        p.add_argument("--children", nargs="*", help="这次跑的全部 alpha")
    p = sub.add_parser("remove")
    p.add_argument("alpha")
    pv = sub.add_parser("verdict", help="【机器专用】对 WorkBuddy 交回来的 best 打分")
    pv.add_argument("alpha")
    pv.add_argument("--best", required=True, help="WorkBuddy 调出来的 alpha id")
    pv.add_argument("--result", default="")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "list":
            items = [x for x in state().values() if a.all or x["status"] in ("todo", "doing")]
            if not items:
                print("队列是空的。")
            for x in items:
                print(f"{x['alpha']}  {LABEL[x['status']]:<4}  加入 {str(x['added'])[:16]}  备注：{x['note'] or '-'}"
                      + (f"\n          结论：{x['result']}" if x["result"] else "")
                      + (f"  最好：{x['best']}" if x["best"] else ""))
        elif a.cmd == "add":
            print("已加入：" + " ".join(add(a.ids, a.note, a.by)))
        elif a.cmd == "take":
            set_status(a.alpha, "doing")
            print(f"{a.alpha} → 处理中")
        elif a.cmd in ("done", "drop"):
            set_status(a.alpha, "done" if a.cmd == "done" else "dropped", a.result, a.best, a.children)
            print(f"{a.alpha} → {'完成' if a.cmd == 'done' else '放弃'}")
        elif a.cmd == "remove":
            remove(a.alpha)
            print(f"{a.alpha} 已移出队列")
        elif a.cmd == "verdict":
            # 这个子命令不联网：after 的读数必须由回测器（有 API session）去读。
            # 这里只做一件事——告诉调用方该走哪条路，避免有人拿假读数手填。
            print("verdict 需要平台读数，不能在本脚本里算。")
            print("正确做法：让回测器调 wb_queue.record_verdict(")
            print(f'    "{a.alpha}", best="{a.best}", before=<交接时的读数>, after=<重读的读数>)')
            print("回测器有 _request_check / final_verdict，能拿到 fail/pending/pc/sc。")
            return 1
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
