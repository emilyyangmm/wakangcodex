"""一阶优先池的遍历进度：回答「这个池子还剩多少没跑」。

为什么要单独一个工具
    WORKFLOW.md 第 36 行要求「抽样、计划内覆盖完成、全量覆盖完成分别汇报」，
    而 `gen_sweet_stage1.py --preview` 每次只打印当前页，看不出总量进度。
    这里把整个优先池拉出来，和 `traversed_index.tsv`（已有结果）对账，
    避免「跑了几批就下结论」——2026-11-20 就因为拿 26/51318 个字段去判
    区域死刑，被用户纠正过一次。

口径
    分母 = 优先池字段数（USA × 配对区交集，已排除 used_fields 与重仓数据集）
    分子 = 该池中在 traversed_index.tsv 里已有可核验结果的字段数
    注意分子是「已触达」，不等于「计划内完成」（后者要求 5 个机制全跑齐）。

用法
    python tools/pool_progress.py                  # 默认 EUR
    python tools/pool_progress.py --partner-region ASI
    python tools/pool_progress.py --limit 40       # 只看前 40 个字段
"""
from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LINE = re.compile(r"^\s*(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+alphaCount=(\d+)\s+USA覆盖=(\S+)\s+(\S+)覆盖=(\S+)\s*$")


def pool(partner: str, limit: int) -> list[dict]:
    """借用生成器的 --preview 输出，避免复制一份容易漂移的选池逻辑。"""
    out = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "gen_sweet_stage1.py"),
         "--partner-region", partner, "--preview", "--batches", str(max(1, limit // 4 + 1))],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
    )
    if out.returncode != 0:
        raise SystemExit(out.stderr.strip() or "生成器预览失败")
    rows = []
    for line in out.stdout.splitlines():
        m = LINE.match(line)
        if not m:
            continue
        pri, created, ds, fld, cnt, usa_cov, _, other_cov = m.groups()
        rows.append({"priority": int(pri), "created": created, "dataset": ds, "field": fld,
                     "alpha_count": int(cnt), "usa_cov": usa_cov, "partner_cov": other_cov})
        if len(rows) >= limit:
            break
    return rows


def touched(partner: str) -> set[tuple[str, str]]:
    """traversed_index.tsv 里 USA 下已有结果的 (dataset, field)。"""
    idx = ROOT / "foundation" / "traversed_index.tsv"
    got: set[tuple[str, str]] = set()
    if not idx.exists():
        return got
    for i, line in enumerate(idx.read_text(encoding="utf-8").splitlines()):
        if i == 0:
            continue
        p = line.split("\t")
        if len(p) >= 6 and p[1] == "USA":
            got.add((p[4], p[5]))
    return got


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--partner-region", default="EUR")
    ap.add_argument("--limit", type=int, default=2000)
    a = ap.parse_args()

    rows = pool(a.partner_region, a.limit)
    have = touched(a.partner_region)
    done = [r for r in rows if (r["dataset"], r["field"]) in have]
    todo = [r for r in rows if (r["dataset"], r["field"]) not in have]

    print(f"配对区 {a.partner_region}：优先池 {len(rows)} 个字段，"
          f"已有结果 {len(done)}（{len(done)/max(len(rows),1)*100:.1f}%），待跑 {len(todo)}")
    print(f"按每批 4 字段、每字段 5 机制估算：待跑需约 {len(todo)/4:.0f} 批 / {len(todo)*5} 条作业")
    if todo:
        print("下一个待跑字段：")
        for r in todo[:8]:
            print(f"  #{r['priority']:<4} {r['created']} {r['dataset']}/{r['field']} "
                  f"a={r['alpha_count']} {a.partner_region}覆盖={r['partner_cov']}")
    by_ds: dict[str, int] = {}
    for r in todo:
        by_ds[r["dataset"]] = by_ds.get(r["dataset"], 0) + 1
    if by_ds:
        print("待跑字段按数据集（前 10）：")
        for ds, n in sorted(by_ds.items(), key=lambda kv: -kv[1])[:10]:
            print(f"  {ds:28s} {n:3d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
