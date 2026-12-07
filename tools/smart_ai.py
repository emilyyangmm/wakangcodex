# -*- coding: utf-8 -*-
"""Smart Machine 的 AI 侧工具：AI（WorkBuddy / Codex / 人工）用它读请求、写简报、下指令、做每晚复盘。

脚本跑量、AI 判断；AI 不进每条模拟的循环，只在三个节点出手（foundation/ai_loop.md）：
  ① 数据集简报   pending → brief <数据集>（生成草稿）→ 人/AI 编辑 → validate
  ② 近失复盘     pending 里的近失种子 → WorkBuddy 2 槽单变量实验 → add lever_result / handoff_done
  ③ 每晚复盘     review（生成复盘草稿）→ AI 读完写指令：add '{"op":...}'

用法（项目根目录）
  .\\py.cmd tools\\smart_ai.py pending                     # 待写简报 + 待复盘近失种子
  .\\py.cmd tools\\smart_ai.py brief fundamental23         # 生成 ai/briefs/fundamental23.draft.json
  .\\py.cmd tools\\smart_ai.py validate                    # 检查全部简报与指令
  .\\py.cmd tools\\smart_ai.py add "{\\"op\\":\\"skip_dataset\\",\\"dataset\\":\\"x\\",\\"reason\\":\\"...\\"}"
  .\\py.cmd tools\\smart_ai.py review                      # 写 40_analysis/smart_review_<日期>.md
所有命令默认计划名 usa_d1_smart，用 --name 切换。本工具从不投递模拟、从不提交 Alpha。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / "tools", ROOT / "foundation"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import smart_policy as P  # noqa: E402
from jobkey import UnparseableExpression, tokenize  # noqa: E402


def read_json(path, default=None):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


class Run:
    def __init__(self, name, root=ROOT):
        self.root = Path(root)
        self.dir = self.root / "30_runs" / f"smart_{name}"
        self.ai = self.dir / "ai"
        self.name = name
        self.plan = read_json(self.dir / "plan.json")
        if not self.plan:
            raise SystemExit(f"找不到 {self.dir / 'plan.json'}：先 smart_machine.py --build")
        self.state = read_json(self.dir / "state.json", {}) or {}

    def dataset_fields(self, dataset):
        return (self.plan.get("dataset_fields") or {}).get(dataset) or [
            f for f in self.plan["fields"] if f["dataset"] == dataset]

    def brief_path(self, dataset):
        return self.ai / "briefs" / f"{dataset}.json"


# ── pending ────────────────────────────────────────────────────────────
def cmd_pending(run, _args):
    requests = sorted((run.ai / "requests").glob("*.json"))
    open_requests = [p for p in requests if not run.brief_path(p.stem).exists()]
    print(f"## 待写简报 {len(open_requests)} 个（脚本会先用默认规则，不会等）")
    for p in open_requests:
        req = read_json(p, {})
        print(f"  {p.stem:<28} 字段 {len(req.get('fields', [])):>4}  计划内 {len(req.get('planned_fields', [])):>3}"
              f"  请求于 {req.get('requested', '')[:16]}")
    done = (run.state.get("ai") or {}).get("handoff_done") or {}
    seeds = [s for s in read_jsonl(run.dir / "handoff_seeds.jsonl") if s.get("family") not in done]
    print(f"\n## 待复盘近失种子 {len(seeds)} 条（WorkBuddy 2 槽）")
    for s in seeds:
        base = s.get("base") or {}
        print(f"  {s['family']}  {s['dataset']}.{s['field']}  {P.fmt(base)}  PC {s.get('pc')}  卡点：{s['reason'][:80]}")
    return 0


# ── brief ──────────────────────────────────────────────────────────────
def cmd_brief(run, args):
    dataset = args.dataset
    req = read_json(run.ai / "requests" / f"{dataset}.json", {}) or {}
    fields = req.get("fields") or run.dataset_fields(dataset)
    if not fields:
        raise SystemExit(f"计划里没有数据集 {dataset}")
    families = defaultdict(list)
    for f in fields:
        families[P.family_of(f["field"]).replace("stem:", "")].append(f["field"])
    draft = {
        "dataset": dataset, "author": args.author, "created": datetime.now().isoformat(timespec="seconds"),
        "skip": False, "skip_reason": "",
        "families": dict(families),
        "same_signal": [],
        "exclude": [],
        "shapes": [],
        "notes": "",
        "_how_to": ("按字段说明的经济含义重新分族（词干只是草稿）；same_signal 里放语义相同、不能互相当腿的族；"
                    "exclude 写 model 类/停更/伪影字段及原因；shapes 最多 2 个，模板用 {w} 代表 "
                    "winsorize(ts_backfill(字段,120),std=4)，可用 families 限定适用的族。"
                    "删掉 _ 开头的键也行，脚本会忽略。改完另存为 <数据集>.json 并运行 validate。"),
        "_fields": [{k: f.get(k) for k in ("field", "type", "alphas", "users", "description",
                                            "category", "subcategory", "date_cov", "created")} for f in fields],
        "_history": req.get("history"),
    }
    out = run.ai / "briefs" / f"{dataset}.draft.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(draft, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"草稿 → {out}（{len(fields)} 个字段，{len(families)} 个词干族）")
    return 0


# ── validate ───────────────────────────────────────────────────────────
def check_directive(run, d):
    error = P.validate_directive(d)
    if error or d.get("op") != "inject":
        return error
    for expr in d["exprs"]:
        try:
            tokenize(expr)
        except UnparseableExpression as exc:
            return f"表达式无法切分：{exc}"
    known = {f["field"] for f in run.dataset_fields(d["dataset"])}
    if known and d["field"] not in known:
        return f"{d['field']} 不在 {d['dataset']} 的字段目录里"
    return None


def cmd_validate(run, _args):
    bad = 0
    for path in sorted((run.ai / "briefs").glob("*.json")):
        if path.name.endswith(".draft.json"):
            continue
        try:
            brief = {k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items()
                     if not str(k).startswith("_")}
        except ValueError as exc:
            print(f"✗ {path.name}: JSON 解析失败 {exc}")
            bad += 1
            continue
        known = {f["field"] for f in run.dataset_fields(path.stem)} or None
        errors = P.validate_brief(brief, known)
        if brief.get("dataset") != path.stem:
            errors.append(f"dataset 字段（{brief.get('dataset')}）和文件名不一致")
        for shape in brief.get("shapes") or []:
            try:
                tokenize(str(shape.get("template", "")).replace("{w}", "x"))
            except UnparseableExpression as exc:
                errors.append(f"形态 {shape.get('name')} 无法切分：{exc}")
        print(("✓ " if not errors else "✗ ") + path.name + ("" if not errors else "：" + "；".join(errors)))
        bad += bool(errors)
    for i, d in enumerate(read_jsonl(run.ai / "directives.jsonl"), 1):
        error = check_directive(run, d)
        if error:
            print(f"✗ directives 第 {i} 行 {d.get('op')}：{error}")
            bad += 1
    print("全部通过" if not bad else f"{bad} 处问题")
    return 1 if bad else 0


# ── add ────────────────────────────────────────────────────────────────
def cmd_add(run, args):
    try:
        d = json.loads(args.json)
    except ValueError as exc:
        raise SystemExit(f"不是合法 JSON：{exc}")
    error = check_directive(run, d)
    if error:
        raise SystemExit(f"拒绝：{error}")
    d.setdefault("by", args.author)
    d.setdefault("ts", datetime.now().isoformat(timespec="seconds"))
    path = run.ai / "directives.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")
    print(f"已追加：{d['op']}（脚本 30 秒内读取，回执见 ai/applied.jsonl）")
    return 0


# ── review ─────────────────────────────────────────────────────────────
def cmd_review(run, args):
    today = datetime.now().strftime("%Y%m%d")
    families = read_jsonl(run.dir / "families.jsonl")
    effects = read_jsonl(run.dir / "pc_effects.jsonl")
    near = read_jsonl(run.dir / "handoff_seeds.jsonl")
    ready = read_jsonl(run.dir / "candidates.jsonl")
    applied = read_jsonl(run.ai / "applied.jsonl")
    progress = read_json(run.dir / "progress.json", {}) or {}
    ai = run.state.get("ai") or {}
    lines = [f"# Smart Machine 每晚复盘 · {run.name} · {today}", "",
             "> 本文件由 `tools/smart_ai.py review` 生成，只陈列证据。下结论、写指令的是 AI/人。"
             "指令写法见 `foundation/ai_loop.md`。", ""]
    lines += ["## 1. 进度", "",
              f"在途 {progress.get('inflight')} / 槽 {progress.get('capacity')}；待投 {progress.get('pending')}；"
              f"计划字段 {progress.get('cursor')}/{progress.get('plan_fields')}；今日投递 {progress.get('posted_today')}"
              f"（占配额 {progress.get('paid_today')}）；最后回执 {progress.get('last_progress')}。",
              f"结论分布：{progress.get('verdicts')}；跳过：{progress.get('skipped')}。", ""]
    by_ds = defaultdict(Counter)
    for f in families:
        by_ds[f["dataset"]][f.get("verdict")] += 1
    lines += ["## 2. 按数据集", "", "| 数据集 | 已结案字段 | READY | NEAR | 无种子 | 伪影 | 其它 | 有简报 |",
              "|---|---:|---:|---:|---:|---:|---:|---|"]
    for ds, c in sorted(by_ds.items(), key=lambda kv: -sum(kv[1].values())):
        other = sum(c.values()) - c["READY"] - c["NEAR"] - c["NO_SEED"] - c["ANOMALY"]
        lines.append(f"| {ds} | {sum(c.values())} | {c['READY']} | {c['NEAR']} | {c['NO_SEED']} | "
                     f"{c['ANOMALY']} | {other} | {'是' if run.brief_path(ds).exists() else '否'} |")
    stats = defaultdict(lambda: [0, 0.0, 0, Counter()])
    for e in effects:
        b, a = P.num(e.get("pc_before")), P.num(e.get("pc_after"))
        if b is None or a is None:
            continue
        s = stats[e.get("lever")]
        s[0] += 1
        s[1] += b - a
        s[2] += int(a <= P.PC_OK < b)
        s[3][e.get("source", "machine")] += 1
    lines += ["", "## 3. PC 调法实测（降幅 = 调前 − 调后）", "",
              "| 调法 | 样本 | 平均降幅 | 把 PC 调过 0.70 | 来源 | 状态 |", "|---|---:|---:|---:|---|---|"]
    disabled = set(ai.get("disabled") or []) - set(ai.get("enabled") or [])
    for lever, (n, drop, passed, src) in sorted(stats.items(), key=lambda kv: -kv[1][1] / max(kv[1][0], 1)):
        lines.append(f"| {lever} | {n} | {drop / n:+.3f} | {passed} | {dict(src)} | "
                     f"{'已关停' if lever in disabled else '在用'} |")
    arms = run.state.get("arms") or {}
    ranked = sorted(((k, v) for k, v in arms.items() if v and v[0]), key=lambda kv: -(kv[1][1] + 1) / (kv[1][0] + 2))
    lines += ["", "## 4. 分组/门控命中率（前 6 / 后 4）", "", "| 分支 | 样本 | 成功 |", "|---|---:|---:|"]
    for k, v in ranked[:6] + ranked[-4:]:
        lines.append(f"| `{k}` | {v[0]} | {v[1]} |")
    done = ai.get("handoff_done") or {}
    lines += ["", f"## 5. 近失种子（{len([n for n in near if n.get('family') not in done])} 条待 WorkBuddy）", "",
              "| 家族 | 字段 | 最好 | PC | 卡点 | 已复盘 |", "|---|---|---|---:|---|---|"]
    for n in near[-30:]:
        lines.append(f"| {n['family']} | {n['dataset']}.{n['field']} | {P.fmt(n.get('base'))} | {n.get('pc')} | "
                     f"{n['reason'][:60]} | {(done.get(n['family']) or {}).get('verdict', '')} |")
    lines += ["", f"## 6. 全项通过 {len(ready)} 条（是否提交由用户决定）", ""]
    lines += [f"- `{c['alpha']}` {c['dataset']}.{c['field']} PC {c['verdict'].get('pc')} SC {c['verdict'].get('sc')}"
              for c in ready[-20:]]
    requests = [p.stem for p in (run.ai / "requests").glob("*.json") if not run.brief_path(p.stem).exists()]
    sugg = run.dir / "blacklist_suggestions.txt"
    lines += ["", "## 7. 待 AI 处理", "",
              f"- 待写简报：{', '.join(requests) or '无'}",
              f"- 黑名单建议（需用户确认后才写 foundation/blacklist.txt）：" +
              (sugg.read_text(encoding='utf-8').strip().replace(chr(10), '；') if sugg.exists() else "无"),
              f"- 最近指令回执：{sum(a['ok'] for a in applied[-20:])}/{len(applied[-20:])} 成功"
              + ("；失败：" + "；".join(f"第{a['line']}行 {a['error']}" for a in applied[-20:] if not a['ok'])
                 if any(not a['ok'] for a in applied[-20:]) else ""),
              "", "## 8. 今晚的决定（AI 填写，写完用 smart_ai.py add 落成指令）", "",
              "| 决定 | 依据（本文第几节/哪条证据） | 指令 |", "|---|---|---|", "|  |  |  |", ""]
    out = run.root / "40_analysis" / f"smart_review_{today}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"复盘草稿 → {out}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--name", default="usa_d1_smart")
    ap.add_argument("--author", default="ai")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pending")
    b = sub.add_parser("brief")
    b.add_argument("dataset")
    sub.add_parser("validate")
    a = sub.add_parser("add")
    a.add_argument("json")
    sub.add_parser("review")
    args = ap.parse_args(argv)
    run = Run(args.name)
    return {"pending": cmd_pending, "brief": cmd_brief, "validate": cmd_validate,
            "add": cmd_add, "review": cmd_review}[args.cmd](run, args)


if __name__ == "__main__":
    raise SystemExit(main())
