"""按最新上架和 alphaCount 1～2 选跨区字段，生成一阶方向快筛。"""
import argparse
import json
import pathlib
from collections import defaultdict
from itertools import groupby, zip_longest

from stage1 import BASE, DEFAULT_PARTNER_REGION, PARTNER_REGIONS, TARGET, make_cases, paired_fields

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--partner-region", type=str.upper, choices=PARTNER_REGIONS,
                    default=DEFAULT_PARTNER_REGION, help="和 USA 取字段交集的一个地区")
parser.add_argument("--offset", type=int, default=0, help="跳过回测顺序中的前 N 个字段")
parser.add_argument("--batches", type=int, default=6, help="生成多少批，每批最多 4 个字段")
parser.add_argument("--preview", action="store_true", help="只列回测顺序")
parser.add_argument("--exclude-tested", action="store_true",
                    help="跳过 traversed_index.tsv 里 USA 已有结果的字段（避免重跑）")
args = parser.parse_args()
if args.offset < 0 or args.batches < 1:
    parser.error("--offset 必须非负，--batches 必须为正")
partner = args.partner_region

# 排除已提交过的字段（避免 SC 自撞）
used = set()
p = pathlib.Path("foundation/used_fields.txt")
if p.exists():
    used = {ln.strip() for ln in p.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.startswith("#")}

rows = paired_fields(partner)

# 排除重仓使用过的数据集（避免 SC 自撞）
HEAVY = {
    'ai_equity_alpha','analyst_consensus','dl_riskfree_returns','intraday_pv_feats',
    'chart_model_alpha','model26','risk70','techindi_model','predictive_starmine',
    'continuation_score','pattern_scores','other455','other460','mmp_nlp_sentiment',
    'global_seasonal_model','news7','sentiment21','sentiment22','fundamental23',
    'model264','model38','analyst15','model77','pv1','tech_chart_model',
    'chart_cnn_alpha','analyst_revision_horizons','multifactor_return_pred',
    'earnings4','model354','analyst69','fundamental14','risk82','pv52','analyst10',
}

# 日期优先；同一天按数据集轮转，每个数据集内部保留覆盖率排序。
eligible = [row for row in rows if row[0] not in HEAVY and row[1] not in used]
ordered = []
for _, cohort in groupby(eligible, key=lambda row: row[4]):
    by_dataset = defaultdict(list)
    for row in cohort:
        by_dataset[row[0]].append(row)
    for turn in zip_longest(*by_dataset.values()):
        ordered.extend(row for row in turn if row is not None)

fields_per_batch = 4

# 跳过已测字段：优先池里剩下的字段是散在序列中的，不先滤掉就会不停重跑。
# 只在生成时生效；`--preview` 不带这个开关时仍显示完整池子，供 pool_progress.py 算分母。
if args.exclude_tested:
    idx = pathlib.Path("foundation/traversed_index.tsv")
    tested: set[tuple[str, str]] = set()
    if idx.exists():
        for ln in idx.read_text(encoding="utf-8").splitlines()[1:]:
            parts = ln.split("\t")
            # 列序：dim_key region universe delay dataset field
            if len(parts) >= 6 and parts[1] == "USA":
                tested.add((parts[4], parts[5]))
    before = len(ordered)
    ordered = [row for row in ordered if (row[0], row[1]) not in tested]
    print(f"   已排除已测字段 {before - len(ordered)} 个")

selected = ordered[args.offset:args.offset + args.batches * fields_per_batch]
print(f"USA × {partner} 交集 {len(rows)} 个；排除已用字段和重仓库后 {len(ordered)} 个，只跑 USA")
if not selected:
    raise SystemExit("当前顺序范围内没有符合条件的优先字段")
for priority, (ds, f, _, count, created, other_cov, usa_cov) in enumerate(selected, args.offset + 1):
    print(f"{priority:>3} {created or '未知'} {ds} {f} "
          f"alphaCount={count} USA覆盖={usa_cov} {partner}覆盖={other_cov}")
if args.preview:
    raise SystemExit(0)

queue = pathlib.Path(f"30_runs/sweet_fast_usa_{partner.lower()}_new12_{args.offset}_queue.json")
if queue.exists():
    raise SystemExit(f"{queue} 已存在，保留已生成的批次清单")

tags = []
for bi in range(args.batches):
    part = selected[bi * fields_per_batch:(bi + 1) * fields_per_batch]
    if not part:
        break
    cases = make_cases([row[:4] for row in part], prefix="x")
    tag = f"s1_sw_usa_{partner.lower()}_new12_{args.offset + bi * fields_per_batch + 1}"
    spec = {
        "tag": tag, "research_id": "R20261120_010", "created": "2026-11-20",
        "theme": "stage1_sweet_fast", "region": "USA", "universe": "TOP3000", "delay": 1,
        "allow_same_expr": True, "strict_single_dataset": True,
        "settings": BASE, "fields": [row[1] for row in part], "cases": cases,
        "partner_region": partner, "partner_trigger": "USA_SUBMIT_READY",
        "field_selection": {"alpha_count_range": [1, 2], "order": "newest_first",
                            "offset": args.offset + bi * fields_per_batch},
        "target": TARGET,
        "stop_rules": ["每字段 5 条，只跑 USA；USA 调参并核验为可提交后，再在配对区验证同字段、同表达式"],
    }
    with pathlib.Path(f"20_batches/{tag}.json").open("x", encoding="utf-8") as handle:
        json.dump(spec, handle, ensure_ascii=False, indent=2)
    tags.append(tag)
    ds_list = ", ".join(row[0] for row in part)
    print(f"{tag}: {len(cases)} 条 | {ds_list}")

with queue.open("x", encoding="utf-8") as handle:
    json.dump(tags, handle, ensure_ascii=False, indent=2)
print("批次:", tags)
