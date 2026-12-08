"""一阶字段方向快筛；可显式生成完整 Alpha Machine 网格。

⚠️ 措辞修正（2026-11-20，Codex 审查）
    本生成器覆盖 machine_lib 的 **完整 ops_set**（basic_ops + ts_ops），
    与 `first_order_factory(fields, ops_set)` 一致：MATRIX 62 条 / VECTOR 124 条。
    但配套 Notebook 的示例只传 `ts_ops`（56 / 112 条）、用 TOP1000、初始 decay=1。
    因此准确说法是「基于 Alpha Machine 的一阶扩展版」，不是"完全对齐"。

规格来源
    C:\\Users\\杨文新\\Desktop\\挖矿052\\consultant(2)\\consultant\\machine_lib.py
      basic_ops = reverse, inverse, rank, zscore, quantile, normalize
      ts_ops    = ts_rank, ts_zscore, ts_delta, ts_sum, ts_delay, ts_std_dev,
                  ts_mean, ts_arg_min, ts_arg_max, ts_scale, ts_quantile
      windows   = [5, 22, 66, 120, 240]
      wrapper   = winsorize(ts_backfill(F,120), std=4)
      VECTOR    = vec_avg / vec_sum

字段选择（P1-3 修复）
    优先池 alphaCount ∈ [1,2]，**排除** used_fields.txt（避免 SC 自撞），
    先和一个 RA 子地区取同字段、同数据集、同类型的交集，再按 USA 上架时间排序。

用法
    python tools/stage1.py <dataset> --partner-region EUR --fields 5 [--mode fast|full]
    python tools/stage1.py <dataset> --expand-from <已完成的快筛tag>
"""
import argparse
import json
import pathlib
import sqlite3
from contextlib import closing

BASIC_OPS = ["reverse", "inverse", "rank", "zscore", "quantile", "normalize"]
TS_OPS = ["ts_rank", "ts_zscore", "ts_delta", "ts_sum", "ts_delay",
          "ts_std_dev", "ts_mean", "ts_arg_min", "ts_arg_max", "ts_scale",
          "ts_quantile"]
WINDOWS = [5, 22, 66, 120, 240]
VEC_OPS = ["vec_avg", "vec_sum"]
PARTNER_REGIONS = ("EUR", "ASI", "GLB")
DEFAULT_PARTNER_REGION = "EUR"

# 一阶对照：只负责「哪个方向有信号」（截面 vs 时序），窗口留给二阶邻居扫描。
#
# 2026-11-26 按实测改版（依据：全库 9628 条 traversed_index + 24309 条一阶实测）
#   level       n=5483 中位0.370 ≥1.58:13.6%   ✅
#   rank        n=4977 中位0.380 ≥1.58:11.1%   ✅
#   ts_rank22   n=4646 中位0.290 ≥1.58: 4.8% ≥2.0:2.4%  ← 唯一能出 2.0 的时序算子
#   ts_delta5   n=4518 中位0.280 ≥1.58: 3.2%   🟡 保留（变化方向）
#   ts_std22    n=4313 中位0.260 ≥1.58: 0.2% ≥2.0:0.0%  ❌ 删除：占1/5额度近乎零产出
# 新增两条补时序通道的缺口（原来 11 个 ts_ops 里只跑了 2 个）：
#   ts_zscore22 —— rank 的时序版，对「均值回复」型字段比 ts_rank 更敏感
#   ts_quantile22 —— 分布形状，与 ts_rank 同族但分位口径不同
FAST_SHAPES = (
    ("level", "{w}", "level", "level"),
    ("rank", "rank({w})", "cross_section", "cross_section"),
    ("ts_delta5", "ts_delta({w},5)", "time_series", "change"),
    ("ts_rank22", "ts_rank({w},22)", "time_series", "relative_position"),
    ("ts_zscore22", "ts_zscore({w},22)", "time_series", "standardized"),
    ("ts_quantile22", "ts_quantile({w},22)", "time_series", "distribution"),
)
FAST_AXES = {name: axis for name, _, axis, _ in FAST_SHAPES}
FAST_MECH = {name: mech for name, _, _, mech in FAST_SHAPES}
EXPANSION_WINDOWS = {
    "ts_delta5": ("ts_delta", (3, 10)),
    "ts_delta22": ("ts_delta", (10, 44)),
    "ts_rank22": ("ts_rank", (10, 44)),
    "ts_zscore22": ("ts_zscore", (10, 44)),
    "ts_quantile22": ("ts_quantile", (10, 44)),
}

BASE = {
    "instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000", "delay": 1,
    "decay": 4, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
    "pasteurization": "ON", "unitHandling": "VERIFY", "nanHandling": "ON",
    "maxTrade": "ON", "maxPosition": "OFF", "language": "FASTEXPR",
    "visualization": False, "startDate": "2014-01-01", "endDate": "2023-12-31",
    # 2026-11-26 用户决定「以后都跑 FULL」。
    # 原因（群里同行确认）：maxTrade=ON 在 QUICK 模式下**不生效**，所以 QUICK 和 FULL
    # 的差距不只是噪音，而是「有没有 maxTrade 约束」的差别，有些地区差很大。
    # 代价：FULL 单条比 QUICK 慢一个量级，日吞吐大约降到 1/3；换来的是
    # 一阶结论直接可信，不再出现「QUICK 好看、FULL 一跑就废」（34% 的族曾栽在这）。
    "simulationMode": "FULL",
}

TARGET = {"channel": "REGULAR", "sharpe_min": 1.2, "fitness_min": 0.7,
          "tvr_range": [0.15, 0.30]}


def paired_fields(partner_region: str, dataset: str | None = None) -> list[tuple]:
    """USA 新字段优先池 × 一个配对区。另一侧的使用量不参与 USA 筛选。"""
    with closing(sqlite3.connect("foundation/field_meta.sqlite")) as con:
        con.execute("PRAGMA temp_store=MEMORY")
        columns = {row[1] for row in con.execute("PRAGMA table_info(field_meta)")}
        created = "usa.created" if "created" in columns else "NULL"
        dataset_clause = "AND usa.dataset = ?" if dataset is not None else ""
        params = (partner_region, dataset) if dataset is not None else (partner_region,)
        return con.execute(
            f"""
            SELECT usa.dataset, usa.field, usa.type, usa.alphas,
                   {created} AS created, partner.sec_cov, usa.sec_cov
            FROM field_meta AS usa
            JOIN field_meta AS partner
              ON partner.region = ? AND partner.field = usa.field
             AND partner.dataset = usa.dataset AND partner.type = usa.type
            WHERE usa.region = 'USA' AND usa.sec_cov >= 0.9
              AND usa.alphas BETWEEN 1 AND 2 AND usa.type IN ('MATRIX', 'VECTOR')
              {dataset_clause}
            ORDER BY created DESC, partner.sec_cov DESC, usa.sec_cov DESC, usa.field
            """,
            params,
        ).fetchall()


def wrap(x: str) -> str:
    return f"winsorize(ts_backfill({x},120),std=4)"


def first_order_full(field: str, ftype: str) -> list[tuple[str, str]]:
    """完整 ops_set：MATRIX 62 / VECTOR 124。"""
    outs = []
    bases = [field] if ftype == "MATRIX" else [f"{op}({field})" for op in VEC_OPS]
    for b in bases:
        w = wrap(b)
        outs.append((w, "level"))
        for op in BASIC_OPS:
            outs.append((f"{op}({w})", op))
        for op in TS_OPS:
            for d in WINDOWS:
                outs.append((f"{op}({w},{d})", f"{op}{d}"))
    return outs


def first_order_fast(field: str, ftype: str, group: str | None = None) -> list[tuple[str, str]]:
    """每字段 5 个对照。VECTOR 初筛以 vec_avg 作单一聚合基线。

    group：给 Power Pool / ASI 用。官方 Workshop 03 第 05 节写明
    「global pan-Asia ranks can push Japanese stocks systematically low」——
    全局 `rank()` 把日本股丢进全亚洲一起排，系统性地压低，直接导致
    LOW_ASI_JPN_SHARPE 挂掉（我们 21 条 model 里 19 条就是死在这）。
    所以 PP 模式下把截面排名换成 `group_rank(..., country)`，让日本股在本国同业里排。
    另外 4 条形态（原值 / ts_delta / ts_rank / ts_std）都是时序或原值，不涉及跨截面，保持不动。
    """
    w = wrap(f"vec_avg({field})" if ftype == "VECTOR" else field)
    out = []
    for name, template, _, _ in FAST_SHAPES:
        tpl = template
        if group and tpl.startswith("rank("):
            tpl = f"group_rank({{w}},{group})"
        out.append((tpl.format(w=w), name))
    return out


def make_cases(picked, mode: str = "fast", prefix: str = "c", group: str | None = None) -> list[dict]:
    """按代表式轮转字段，优先让所有字段拿到第一轮信息。"""
    gen = first_order_full if mode == "full" else first_order_fast
    rows = []
    for dataset, field, ftype, count in picked:
        probes = []
        shapes = (gen(field, ftype, group) if mode != "full" else gen(field, ftype))
        if mode == 'hkg':
            w = wrap(f'vec_avg({field})' if ftype == 'VECTOR' else field)
            shapes = [(f'group_rank({w},industry)','group_rank_industry'),
                      (f'group_zscore({w},industry)','group_zscore_industry')] + shapes
        for expr, shape in shapes:
            mechanism = FAST_MECH.get(shape) or shape.rstrip("0123456789")
            axis = FAST_AXES.get(shape)
            probes.append({
                "dataset": dataset, "fields": [field], "field_type": ftype,
                "expr": expr, "probe": shape, "mechanism": mechanism,
                "note": f"{dataset} · {field[:30]} · {shape} · {ftype} · a={count}",
                **({"signal_axis": axis} if mode == "fast" and axis else {}),
            })
        rows.append(probes)
    cases = []
    for depth in range(max(map(len, rows), default=0)):
        for probes in rows:
            if depth < len(probes):
                cases.append({"tag": f"{prefix}{len(cases) + 1}", **probes[depth]})
    return cases


def expansion_from(tag: str, dataset: str):
    """读取已完成的快筛，每字段按最高达标时序种子生成两个邻窗。"""
    from coverage import ROOT, analyze

    run = ROOT / "30_runs" / f"wave_{tag}"
    source = json.loads((run / "spec.json").read_text(encoding="utf-8"))
    if source.get("theme") not in {"stage1_fast", "stage1_sweet_fast"}:
        raise ValueError("来源必须是新版一阶方向快筛")
    report = analyze(tag)
    if not report.get("CONCLUDABLE"):
        raise ValueError("快筛尚未完成或有待核回执，先完成首轮")
    job_rows = (run / "jobs.jsonl").read_text(encoding="utf-8").splitlines()
    jobs = {job["job"]: job["case"] for job in map(json.loads, filter(str.strip, job_rows))}
    cases = []
    chosen = set()
    for seed in sorted(report["seeds"], key=lambda row: abs(row["sharpe"]), reverse=True):
        case = jobs[seed["job"]]
        shape = case.get("probe")
        if case["dataset"] != dataset or shape not in EXPANSION_WINDOWS:
            continue
        field = case["fields"][0]
        if field in chosen:
            continue
        chosen.add(field)
        op, windows = EXPANSION_WINDOWS[shape]
        raw = f"vec_avg({field})" if case["field_type"] == "VECTOR" else field
        for window in windows:
            cases.append({
                **case, "tag": f"c{len(cases) + 1}",
                "expr": f"{op}({wrap(raw)},{window})",
                "probe": f"{op}{window}",
                "parent_alpha": seed["alpha"], "parent_direction": seed["direction"],
                "note": f"{dataset} · {field} · {op}{window} · 邻窗自 {seed['alpha']}",
            })
    return source, cases


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--fields", type=int, default=5)
    ap.add_argument("--mode", choices=["fast", "full"], default="fast")
    ap.add_argument("--research-id", default="")
    ap.add_argument("--tag", default="")
    ap.add_argument("--partner-region", type=str.upper, choices=PARTNER_REGIONS,
                    help=f"只选 USA 与该地区的交集；默认 {DEFAULT_PARTNER_REGION}")
    ap.add_argument("--expand-from", help="快筛 tag；只给已入围的时序字段补两个邻窗")
    ap.add_argument("--exclude-tested", action="store_true",
                    help="跳过 foundation/traversed_index.tsv 中已有结果的字段（避免重复铺）")
    a = ap.parse_args()

    if a.expand_from:
        if a.mode != "fast" or a.partner_region:
            ap.error("--expand-from 沿用来源地区配对，不能另设 --mode full 或 --partner-region")
        try:
            source, cases = expansion_from(a.expand_from, a.dataset)
        except (OSError, ValueError) as exc:
            ap.error(str(exc))
        if not cases:
            print("无达标时序种子可扩窗；截面或水平种子可直接进入下一轮")
            return 0
        tag = a.tag or f"{a.expand_from}_{a.dataset}_near"
        spec = {
            **source, "tag": tag, "theme": "stage1_neighbors", "parent_batch": a.expand_from,
            "research_id": a.research_id or f"R{time_stamp()}",
            "fields": list(dict.fromkeys(c["fields"][0] for c in cases)), "cases": cases,
            "stop_rules": ["只复测首轮达标时序种子的两个相邻窗口"],
        }
    else:
        used = set()
        p = pathlib.Path("foundation/used_fields.txt")
        if p.exists():
            used = {ln.strip() for ln in p.read_text(encoding="utf-8").splitlines()
                    if ln.strip() and not ln.startswith("#")}

        partner = a.partner_region or DEFAULT_PARTNER_REGION
        rows = paired_fields(partner, a.dataset)

        tested = set()
        if a.exclude_tested:
            idx = pathlib.Path("foundation/traversed_index.tsv")
            if idx.exists():
                for ln in idx.read_text(encoding="utf-8").splitlines()[1:]:
                    parts = ln.split("\t")
                    # traversed_index.tsv 列序：dim_key region universe delay dataset field
                    # 旧代码按 parts[1]==dataset / parts[2]==field 取，实际取到的是 region/universe，
                    # 结果 tested 恒为空，--exclude-tested 静默失效。
                    if len(parts) >= 6 and parts[1] == "USA" and parts[4] == a.dataset:
                        if parts[5]:
                            tested.add(parts[5])

        picked = [row for row in rows if row[1] not in used and row[1] not in tested][: a.fields]
        if tested:
            print(f"   已排除已测字段 {len(tested)} 个")
        if not picked:
            print(f"{a.dataset}: USA × {partner} 交集中无可选字段（USA alphaCount 1～2）")
            return 1
        print(f"{a.dataset}: USA × {partner} 交集 {len(rows)} 个，选中 {len(picked)} 个，只跑 USA")
        for _, f, t, al, created, other_cov, _ in picked:
            print(f"   {f} ({t}, alphaCount={al}, 上架={created or '未知'}, {partner}覆盖={other_cov})")

        cases = make_cases([row[:4] for row in picked], a.mode)
        suffix = "fast5" if a.mode == "fast" else "full"
        tag = a.tag or f"s1_{a.dataset}_usa_{partner.lower()}_new12_{suffix}"
        spec = {
            "tag": tag,
            "research_id": a.research_id or f"R{time_stamp()}",
            "created": "2026-11-20",
            "theme": f"stage1_{a.mode}", "region": "USA", "universe": "TOP3000", "delay": 1,
            "allow_same_expr": True, "strict_single_dataset": True,
            "settings": BASE, "fields": [row[1] for row in picked], "cases": cases,
            "partner_region": partner, "partner_trigger": "USA_SUBMIT_READY",
            "eligible_pair_fields": len(rows),
            "field_selection": {"alpha_count_range": [1, 2], "order": "newest_first"},
            "target": TARGET,
            "stop_rules": [
                "一阶只跑 USA；USA 调参并核验为可提交后，再用配对区适用设置验证同字段、同表达式",
                "正负达标均保留；负向候选先取反验证，再进入修复",
            ],
        }
    out = pathlib.Path(f"20_batches/{tag}.json")
    try:
        with out.open("x", encoding="utf-8") as handle:
            json.dump(spec, handle, ensure_ascii=False, indent=2)
    except FileExistsError:
        ap.error(f"{out} 已存在，使用新 --tag 保留旧批次")
    print(f"→ {out}  共 {len(cases)} 条")
    return 0


def time_stamp() -> str:
    import time
    return time.strftime("%Y%m%d_%H%M")


if __name__ == "__main__":
    raise SystemExit(main())
