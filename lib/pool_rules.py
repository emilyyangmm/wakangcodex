# -*- coding: utf-8 -*-
"""字段池的四层防撞车 + 排序（唯一实现，回测器和蓝海清单共用）。

为什么要抽出来
    2026-11-26 查明：smart_machine 的 build_plan 已经接了撞车层，但真正决定
    「每天跑哪些 alphas=0 蓝海字段」的是 foundation/free_fields_usa_top3000_d1.json，
    那份清单由 tools/free_fields.py 生成，只剔了字段级黑名单（16 条），
    库级黑名单 / PC 撞死库 / 撞车地图一个都没接，排序也只有 tested+coverage。
    结果 5393 个蓝海字段里 2079 个（39%）落在已判死的库，还按字母序先跑。
    同一套规则必须两处共用，否则改一处、漏一处，白烧额度。

四层剔除（顺序有意义：便宜的先判，也决定 excluded 里的归因）
    1 BLACKLIST       字段级黑名单           foundation/blacklist.txt
    2 DATASET_BLACK   整库零产出            foundation/dataset_blacklist.txt
    3 PC_BLACK        整库生产相关性撞死     foundation/pc_blacklist.txt
    4 TRAVERSED_DEAD  跑过且最高 Sharpe 低   foundation/traversed_index.tsv

排序（field_priority，保留用户原来的三项 + 库命中率）
    蓝海 users=0 +40 / <=10 +25 / <=50 +10
    甜点区 alphas 1~50 +30 / 51~200 +10
    上新 30 天内 +20 / 90 天内 +10
    库命中率 × 50（0~37% ⇒ 0~18.5 分）
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

GOOD_VERDICTS = {"NEAR", "PC_UNKNOWN", "FINAL_FAIL", "EXHAUSTED", "SUBMITTABLE", "READY"}
# 🔴 2026-11-28 修（用户审查两次提出）：原来 FINAL_FAIL / EXHAUSTED 和 READY 一样算「命中」，
# 于是「总能走到终审但总是失败」的库被抬到同一档，排序被推偏。
# 现在按结论给权重：真出货 1.0，只差读数 0.6，走到终审但没过 0.3。
# 保留 GOOD_VERDICTS 是为了兼容外部读这个集合的脚本。
VERDICT_CREDIT = {
    "READY": 1.0, "SUBMITTABLE": 1.0,
    "NEAR": 0.6, "PC_UNKNOWN": 0.6,
    "FINAL_FAIL": 0.3, "EXHAUSTED": 0.3,
}


def _read_list(path: Path, first_token_only: bool = False) -> set:
    """读 `#` 注释行 + 一行一项的清单文件；缺文件返回空集。"""
    if not path.exists():
        return set()
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        out.add(line.split()[0] if first_token_only else line)
    return out


def dataset_blacklist(root) -> set:
    """整库跳过：族数够多但一个种子都没出过的库。"""
    return _read_list(Path(root) / "foundation" / "dataset_blacklist.txt")


def pc_blacklist(root) -> set:
    """【已废弃 2026-11-28】整库 PC 封杀逻辑错误，恒返回空集。

    为什么废弃（用户 2026-11-28 纠正）
        PC 是「这条 alpha 的 PnL 序列 vs 全平台所有用户已提交 alpha 的 PnL」的相关性，
        是**表达式级**指标，不是库级。同一个库里，价值字段和动量字段跑出来的 PC
        可以差 0.5 以上。拿「库内 PC 中位数」去封库，等于一条腿摔了就锯掉整条腿。
        实证：imbalance5 我们只交过 1 条、risk70 只交过 1 条 PC 0.249 ——
        两头的结论都不该推广到整库。

    正确做法
        每条 alpha 模拟出来后**单独测 PC**（tools/pc_snapshot.py 对未提交 alpha 同样能测），
        PC 低的留、高的扔。库级信息只当「先验提示」，写进 foundation/pc_hint.txt，
        不参与任何 skip / admit 判定。

    保留函数签名只为兼容既有调用处（build_plan / free_fields / _mk_plan_sweet）。
    """
    return set()


def traversed_dead_fields(root, floor: float = 0.5, min_trials: int = 4) -> set:
    """撞车地图：跑过、且**所有**组合的最高 |Sharpe| 都低于 floor 的字段。

    两个坑（2026-11-26 都踩过）
        ① 无读数 ≠ 判死。索引里 2818 行 best_sharpe 为空，那是「跑了但没拿到有效回执」
           （INCOMPLETE / 429 / 结果缺失）。原来 float(x or 0) 把它们当 0，整批判死。
        ② 按字段取最高分判，不按行判。同一字段在多个 region/universe/delay 下各一行，
           原来任一行低就判死，会误杀「USA/TOP3000 只有 0.3、USA/TOP1000 有 1.9」的字段。

    🔴 2026-11-28 修（Claude 审查，两条都会真的丢金子）
        ③ **负 Sharpe 不是没信号，是方向反了**。索引里存的是有符号最大值，实测
           `news5 / nws5_active` 记的是 **-2.03**（只试过 1 次），因为 -2.03 < 0.5 被判死，
           而 reverse() 之后就是 +2.03 的强信号 —— 和 11-28 修掉的那个「一阶取反被整批丢弃」
           是同一个错误在另一处的翻版。现在一律取绝对值再比 floor。
        ④ **没有最少试验次数门槛**。实测 5649 条被判死的行里，3322 条只试过 ≤2 次（3032 条只试过 1 次）。
           一种形态、一种中性化没出分就永久出局，等于把「没试够」当成「没信号」。
           现在要求该字段累计有效试验 ≥ min_trials（默认 4）才允许判死。

    口径说明（2026-11-28 用户审查）：索引里的 best_sharpe **不区分 QUICK / FULL**。
    这不是漏洞而是偏保守：QUICK 读数偏高（P39 实测虚高约 1.55 倍），
    所以按它判死只会「少判死」不会「误判死」，方向是安全的。真正要防的是上面 ③ 的符号问题。
    """
    path = Path(root) / "foundation" / "traversed_index.tsv"
    if not path.exists():
        return set()
    header, fi, si, vi = None, -1, -1, -1
    best_by_field: dict[str, float] = {}
    trials_by_field: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        cols = line.split("\t")
        if header is None:
            header = cols
            if "field" not in header or "best_sharpe" not in header:
                return set()
            fi, si = header.index("field"), header.index("best_sharpe")
            vi = header.index("valid") if "valid" in header else -1
            continue
        if len(cols) <= max(fi, si):
            continue
        raw = (cols[si] or "").strip()
        if not raw:
            continue
        try:
            best = abs(float(raw))          # ③ 取绝对值：负 Sharpe = 反向后是正信号
        except ValueError:
            continue
        name = cols[fi]
        cur = best_by_field.get(name)
        if cur is None or best > cur:
            best_by_field[name] = best
        if vi >= 0 and len(cols) > vi:
            try:
                trials_by_field[name] = trials_by_field.get(name, 0) + int(cols[vi] or 0)
            except ValueError:
                pass
    best_by_field.pop("", None)
    # ④ 没试够的字段不判死：宁可在计划里排后面，也不要把「没试够」写成「没信号」
    return {f for f, b in best_by_field.items()
            if b < floor and trials_by_field.get(f, min_trials) >= min_trials}


def dataset_hit_rates(runs) -> dict:
    """每个库的历史命中率 = 加权命中 / 总族数，只统计族数 >= 5 的库。

    权重见 VERDICT_CREDIT：真出货 1.0、只差读数 0.6、走到终审但没过 0.3、其余 0。
    """
    stat = defaultdict(lambda: [0, 0.0])
    for directory in Path(runs).glob("smart_*"):
        path = directory / "families.jsonl"
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            ds = row.get("dataset")
            if not ds:
                continue
            stat[ds][0] += 1
            stat[ds][1] += VERDICT_CREDIT.get(row.get("verdict"), 0.0)
    return {ds: hit / n for ds, (n, hit) in stat.items() if n >= 5}


def field_priority(field, hit_rate: float = 0.0, users=None, today=None) -> float:
    """字段排序分。分数越高越先跑。

    2026-11-26 用户口径（改了权重，不再是「蓝海优先」）
        「先优先跑那种不撞车且最新的字段、有人跑出 alpha 但不多（alphas 不是 0）的甜点区，
          等配额用完再去跑蓝海的 0 alpha。」
        ⇒ 甜点区 alphas 1~50 给最高权重 +40；蓝海 users=0 只 +10，不抢甜点区的位置。
        理由：alphas=0 的库近失率实测全是 0%（P26/P28），而 alphas 1~50 说明至少有人验证过
        有信号、又还没被挖穿 —— 这是唯一「有证据 + 还有空间」的区间。
    """
    score = 0.0
    alphas = field.get("alphas")
    if alphas is not None:
        if 1 <= alphas <= 50:
            score += 40          # 甜点区：有人验证过有信号，但还没被挖穿
        elif 51 <= alphas <= 200:
            score += 10
    if users is not None:
        if users == 0:
            score += 10          # 蓝海：PC 天然干净，但信号没被验证过
        elif users <= 10:
            score += 8
        elif users <= 50:
            score += 4
    created = (field.get("created") or "")[:10]
    if created and today:
        if created >= (today - timedelta(days=30)).isoformat():
            score += 25          # 最近上新
        elif created >= (today - timedelta(days=90)).isoformat():
            score += 10
    score += hit_rate * 50       # 库命中率 0~37% ⇒ 0~18.5 分
    return score


def reject_reason(field, *, blacklist=frozenset(), ds_black=frozenset(),
                  pc_black=frozenset(), traversed_dead=frozenset(),
                  used=frozenset(), screened=frozenset(), model_like=None,
                  allow_model_like=False):
    """四层剔除 + 已有池剔除，返回剔除原因；None 表示可以进池。

    调用方自己维护 seen（去重），这里不管重复。
    """
    if field.get("field") in blacklist:
        return "BLACKLIST"
    if field.get("dataset") in ds_black:
        return "DATASET_BLACK"
    if field.get("dataset") in pc_black:
        return "PC_BLACK"
    if field.get("field") in used:
        return "USED_FIELD"
    if field.get("field") in traversed_dead:
        return "TRAVERSED_DEAD"
    if field.get("field") in screened:
        return "SCREENED"
    if not allow_model_like and model_like is not None and model_like.search(field.get("dataset") or ""):
        return "MODEL_LIKE"
    return None


def interleave_by_dataset(items, score_key="score"):
    """按「库内最高分」轮转，避免 analyst_consensus 这种 700 字段的大库独占前面几百个位。"""
    by_ds = defaultdict(list)
    for it in items:
        by_ds[it["dataset"]].append(it)
    for ds in by_ds:
        by_ds[ds].sort(key=lambda x: -x.get(score_key, 0))
    order = sorted(by_ds, key=lambda d: -by_ds[d][0].get(score_key, 0))
    out = []
    while by_ds:
        for ds in order:
            if ds not in by_ds:
                continue
            out.append(by_ds[ds].pop(0))
            if not by_ds[ds]:
                del by_ds[ds]
    return out
