# -*- coding: utf-8 -*-
"""拉取平台「Alphas = 0」字段清单（不占每日 5000 配额），生成主回测器的免费字段队列。

平台规则（2026-11-25 公告）
    只用 Alphas = 0 字段（可加 PV1 支撑字段 currency/country/exchange/sector/industry/subindustry/
    market/split/adjfactor）的模拟不计入每日 5000。用到 1 个 Alphas > 0 的字段就计入。
    这份清单从公告当天锁定到 12-06，期间即使有人提交也一直算 Alphas = 0；下个主题可能换。

产物：foundation/free_fields_usa_top3000_d1.json
    zero_fields  平台上 Alphas = 0 的全部字段名（判断一条模拟是否免费用）
    fields       排好序的免费回测队列（去掉 model 类数据集、黑名单、低覆盖；没测过的在前，数据集轮转）
主回测器：北京时间 13:00 起算的每日额度（4800）用完后自动切到这个队列，13:00 额度恢复后切回主计划。

用法（项目根目录，需要联网）
    .\\py.cmd -u tools\\free_fields.py                  # 默认 USA / TOP3000 / D1，覆盖率 ≥ 0.5
    .\\py.cmd -u tools\\free_fields.py --min-coverage 0.3
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
from brain_client import BrainClient  # noqa: E402
import pool_rules as pr  # noqa: E402

API = "https://api.worldquantbrain.com"
MODEL_LIKE = re.compile(r"(model|(^|_)dl(_|$)|cnn|chart|pred|neural|deep|(^|_)ml(_|$))", re.I)  # 同 smart_policy
VALID_THROUGH = "2026-12-06"
PAGE = 50


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def get(c, params):
    for attempt in range(8):
        r = c.get(f"{API}/data-fields", params)
        if r.status_code == 200:
            return r.json()
        if r.status_code == 401:
            c.login()
            continue
        if r.status_code == 429:
            time.sleep(min(float(r.headers.get("Retry-After") or 5), 30) + attempt)
            continue
        raise RuntimeError(f"/data-fields HTTP {r.status_code}: {(r.text or '')[:200]}")
    raise RuntimeError("/data-fields 一直被限流")


def fetch(c, region, universe, delay, zero_filter):
    base = {"instrumentType": "EQUITY", "region": region, "delay": delay, "universe": universe, "limit": PAGE}
    if zero_filter:
        base["alphaCount<"] = 0          # 网页上的 alphaCount%3C=0
    out, off, total = [], 0, None
    while True:
        j = get(c, {**base, "offset": off})
        page = j.get("results") or []
        total = j.get("count", total)
        out += page
        off += PAGE
        if off % 2000 == 0:
            log(f"  已拉 {len(out)} / {total}")
        if not page or (total is not None and off >= total):
            break
        time.sleep(0.05)
    return out, total


def tested_fields():
    """本地已经回测过的 USA 字段（排在队列后面，不剔除）。"""
    names = set()
    tsv = ROOT / "foundation" / "traversed_index.tsv"
    if tsv.exists():
        for line in tsv.read_text(encoding="utf-8").splitlines()[1:]:
            p = line.split("\t")
            if len(p) > 5 and (p[1] or "USA") == "USA":
                names.add(p[5])
    for jp in (ROOT / "30_runs").glob("wave_*/jobs.jsonl"):
        for line in jp.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                case = (json.loads(line).get("case") or {})
            except ValueError:
                continue
            for f in case.get("fields") or []:
                names.add(f)
    return names


def blacklist():
    p = ROOT / "foundation" / "blacklist.txt"
    if not p.exists():
        return set()
    return {l.split("#")[0].strip() for l in p.read_text(encoding="utf-8").splitlines() if l.split("#")[0].strip()}


def reorder_existing(a):
    """离线重排现有清单（不联网）：用四层剔除 + field_priority 重新过一遍。

    用途：验证规则效果 / 就地换掉线上队列。现有 fields 已被老规则过滤过
    （剔过 model 类和低覆盖），所以只能在此基础上收紧，不能恢复被误删的。
    真正补全要联网重拉（不加 --reorder-write 时只打印，不写盘）。
    """
    path = ROOT / "foundation" / f"free_fields_{a.region.lower()}_{a.universe.lower()}_d{a.delay}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    fields = data.get("fields") or []
    ds_black, pc_black = pr.dataset_blacklist(ROOT), pr.pc_blacklist(ROOT)
    dead, hit = pr.traversed_dead_fields(ROOT), pr.dataset_hit_rates(ROOT / "30_runs")
    today = datetime.now().date()
    excluded, kept = defaultdict(int), []
    for f in fields:
        ds = f.get("dataset") or ""
        if ds in ds_black:
            excluded["库黑名单（零产出）"] += 1
        elif ds in pc_black:
            excluded["库 PC 撞死"] += 1
        elif f.get("field") in dead:
            excluded["撞车地图判死"] += 1
        else:
            g = dict(f)
            g["score"] = pr.field_priority(g, hit.get(ds, 0.0), g.get("users"), today)
            kept.append(g)
    fresh = [f for f in kept if not f.get("tested")]
    old = [f for f in kept if f.get("tested")]
    queue = pr.interleave_by_dataset(fresh) + pr.interleave_by_dataset(old)
    log(f"[离线重排] 原 {len(fields)} → 留 {len(queue)}（没测过 {len(fresh)}）；剔除 {dict(excluded)}")
    log("前 20：")
    for f in queue[:20]:
        log(f"  {f['score']:5.1f} {f['dataset']:22s} {f['field'][:44]:44s} users={f.get('users')} "
            f"cov={f.get('coverage')}")
    if not a.reorder_write:
        log("（只打印，没写盘；加 --reorder-write 才会替换线上队列）")
        return 0
    data["fields"] = queue
    data["untested"] = len(fresh)
    data["datasets"] = len({f["dataset"] for f in queue})
    data["excluded"] = dict(excluded)
    data["reordered"] = datetime.now().astimezone().isoformat(timespec="seconds")
    data["reorder_note"] = ("2026-11-26 四层剔除重排：原清单只剔字段黑名单，"
                            "库黑名单/PC 撞死库/撞车地图都没接，且按字母序排。")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
    log(f"已写 {path}（{len(queue)} 个字段，{data['datasets']} 个库）。主回测器重启后生效。")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--region", default="USA")
    ap.add_argument("--universe", default="TOP3000")
    ap.add_argument("--delay", type=int, default=1)
    ap.add_argument("--min-coverage", type=float, default=0.5)
    ap.add_argument("--reorder-only", action="store_true",
                    help="不联网，用现有 json 的 fields 重跑四层剔除+排序（只打印，验证规则用）")
    ap.add_argument("--reorder-write", action="store_true",
                    help="配合 --reorder-only：把重排结果写回线上 json（会删掉被剔除的字段）")
    a = ap.parse_args(argv)
    if a.reorder_only:
        return reorder_existing(a)
    c = BrainClient()
    c.login()

    log("先试平台的 Alphas = 0 过滤…")
    rows, total = fetch(c, a.region, a.universe, a.delay, zero_filter=True)
    bad = [r for r in rows if (r.get("alphaCount") or 0) != 0]
    if bad or not rows:
        log(f"过滤没生效（返回 {len(rows)} 条，其中 {len(bad)} 条 Alphas > 0），改为全量拉取再本地筛，要几分钟…")
        rows, total = fetch(c, a.region, a.universe, a.delay, zero_filter=False)
        rows = [r for r in rows if r.get("alphaCount") == 0]
    log(f"平台 Alphas = 0 字段：{len(rows)} 个")

    zero = sorted({r["id"] for r in rows if r.get("id")})
    tested, black = tested_fields(), blacklist()
    # 四层防撞车（2026-11-26）：原来只剔字段级黑名单，库级黑名单 / PC 撞死库 / 撞车地图
    # 一个都没接，导致 5393 个蓝海字段里 2079 个（39%）落在已判死的库，白烧额度。
    ds_black = pr.dataset_blacklist(ROOT)
    pc_black = pr.pc_blacklist(ROOT)
    dead = pr.traversed_dead_fields(ROOT)
    hit = pr.dataset_hit_rates(ROOT / "30_runs")
    today = datetime.now().date()
    excluded = defaultdict(int)
    by_ds = defaultdict(list)
    for r in rows:
        ds = (r.get("dataset") or {}).get("id") or ""
        cat = ((r.get("category") or {}).get("id") or "").lower()
        ftype = r.get("type")
        cov = r.get("coverage")
        if ftype not in ("MATRIX", "VECTOR"):
            excluded[f"类型 {ftype}"] += 1
            continue
        if ds == "model110":
            excluded["model110 禁用库"] += 1
            continue
        if r["id"] in black:
            excluded["字段黑名单"] += 1
            continue
        if ds in ds_black:
            excluded["库黑名单（零产出）"] += 1
            continue
        if ds in pc_black:
            excluded["库 PC 撞死"] += 1
            continue
        if r["id"] in dead:
            excluded["撞车地图判死"] += 1
            continue
        if cov is not None and cov < a.min_coverage:
            excluded[f"覆盖率 < {a.min_coverage}"] += 1
            continue
        item = {"dataset": ds, "field": r["id"], "type": ftype, "alphas": 0, "coverage": cov,
                "users": r.get("userCount"), "category": cat, "created": r.get("dateCreated"),
                "tested": r["id"] in tested, "source": "free_pool"}
        item["score"] = pr.field_priority(item, hit.get(ds, 0.0), item["users"], today)
        by_ds[ds].append(item)

    # 排序：没测过的在前（蓝海 + 甜点区 + 上新 + 库命中率打分，按库最高分轮转避免大库独占），
    # 测过的排后面兜底。原来是按 tested + coverage + 字母序，等于没有优先级。
    fresh, old = [], []
    for items in by_ds.values():
        for it in items:
            (old if it["tested"] else fresh).append(it)
    queue = pr.interleave_by_dataset(fresh) + pr.interleave_by_dataset(old)

    out = ROOT / "foundation" / f"free_fields_{a.region.lower()}_{a.universe.lower()}_d{a.delay}.json"
    data = {"fetched": datetime.now().astimezone().isoformat(timespec="seconds"), "region": a.region,
            "universe": a.universe, "delay": a.delay, "valid_through": VALID_THROUGH,
            "rule": "只用 Alphas = 0 字段 + PV1 支撑字段的模拟不计入每日 5000",
            "zero_fields": zero, "fields": queue, "excluded": dict(excluded),
            "datasets": len(by_ds), "untested": sum(1 for f in queue if not f["tested"])}
    out.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
    log(f"免费队列 {len(queue)} 个字段（没测过的 {data['untested']} 个，{len(by_ds)} 个数据集）；"
        f"剔除 {dict(excluded)}")
    log(f"已写 {out}（有效期到 {VALID_THROUGH}）。主回测器重启后生效。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
