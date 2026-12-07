# -*- coding: utf-8 -*-
"""把别的地区跑出来的精简 alpha 搬到 ASI/D1 Power Pool 试（官方 Workshop 03「路线 A」）。

挑哪些
    本地所有回测记录里：FULL、Sharpe ≥ 1.2、Fitness ≥ 0.6、不是伪影、不超过 8 个算子和 3 个字段，
    来源不是 ASI、不用 model 类数据集（名字像 model 或类别是 model）、不用 USA 专属分组（pv13/sta1/sta2）。
    同一个字段只搬最好的一条（按 Fitness），已经搬过、或 ASI 计划里已经测过的字段跳过。
怎么核对
    每个用到的字段都到平台实时查 ASI / MINVOL1M / D1 有没有（本地目录是旧的），类型（MATRIX/VECTOR）要一致。
搬成什么
    每条两个版本：① 原样（表达式不改，ASI 默认设置）；② 外层分组改成 country
    （group_*(…, subindustry/industry/sector/market) → country；本来没有分组的外面套 group_rank(…, country)）。
    两版都要 ≤ 8 个算子、≤ 3 个字段。写 inject 指令给 ASI 计划：直接从 FULL 确认开始，
    之后照常走 Power Pool 规则的调整、分组、门控、终审（Robust Universe、日本稳健性）。
每天多少
    默认 20 条（按北京时间 13:00 分界的配额日计数），记在 30_runs/smart_<计划>/ported.jsonl。

用法（项目根目录）
    .\\py.cmd -u tools\\port_to_asi.py --offline --dry-run   # 不联网，用本地目录预览会挑哪些
    .\\py.cmd -u tools\\port_to_asi.py                       # 联网核对字段并下指令（每天 20 条）
ASI 守护带 --daily-hook 启动时，每个配额日自动跑一次（启动ASI回测.bat 已带）。只回测，不提交。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(ROOT / "tools"))
import smart_policy as P  # noqa: E402

API = "https://api.worldquantbrain.com"
RUNS = ROOT / "30_runs"
USA_ONLY_GROUPS = re.compile(r"\b(pv13_\w+|sta1_\w+|sta2_\w+)\b")
BASIC = r"subindustry|industry|sector|market"
MAX_OPS, MAX_FIELDS = 8, 3
# 元数据字段（币种代码、标记、日期、类型…）：USA 上的 Sharpe 多半来自「预测被更新」这类事件，
# 日本的币种代码永远是 JPY、ts_delta 恒为 0 ⇒ 日本稳健性挂（2026-11-25 vRY8LlPb：JPN 0.37）。
META_TOKENS = {"currency", "flag", "code", "date", "type", "status", "id", "indicator", "version"}
# Workshop 03：这两个库在 ASI 覆盖很稀（analyst15 0.99→0.39、earnings6 0.99→0.46）
ASI_SPARSE = {"analyst15", "earnings6"}
# Workshop 03 推荐的、日本覆盖好的非 model 数据集：同等条件下优先搬
JPN_FRIENDLY = {"fundamental23", "fundamental17", "analyst69", "shortinterest3", "imbalance5"}


def is_meta_field(field):
    return bool(set(re.split(r"[_\d]+", field.lower())) & META_TOKENS)


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def quota_day(ts=None):
    tz = timezone(timedelta(hours=8))
    return datetime.fromtimestamp((ts or time.time()) - 13 * 3600, tz).strftime("%Y-%m-%d")


def read_jsonl(p):
    p = Path(p)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def data_fields(expr):
    return P.field_identifiers(expr or "") - P.SUPPORT_FIELDS


def country_version(expr):
    out, n = re.subn(rf",\s*({BASIC})\s*\)", ",country)", expr)
    if n:
        return out
    if re.search(r",\s*country\s*\)", expr):
        return None                                  # 本来就是 country 分组：没有第二版
    return f"group_rank({expr},country)"


def compact(expr):
    return P.count_ops(expr) <= MAX_OPS and len(data_fields(expr)) <= MAX_FIELDS


def candidates(rows, meta, skip_fields):
    """rows = panel.all_rows()；meta = panel.field_meta()[0]。返回按 Fitness 排序、每个字段一条。"""
    best = {}
    for r in rows:
        expr = r.get("expr") or ""
        if (r.get("mode") != "FULL" or r.get("region") == "ASI" or r["sh"] is None or r["fit"] is None
                or r["sh"] < 1.2 or r["fit"] < 0.6 or abs(r["sh"]) > 5 or abs(r["fit"]) > 4
                or not r.get("alpha") or "\n" in expr or ";" in expr or USA_ONLY_GROUPS.search(expr)):
            continue
        if not compact(expr):
            continue
        fields = data_fields(expr)
        region = r.get("region") or "USA"
        main = (r.get("field") or "").split(" + ")[0]
        if main not in fields:
            main = sorted(fields)[0] if fields else None
        if not main or main in skip_fields or any(is_meta_field(f) for f in fields):
            continue
        datasets = [d for d in (r.get("dataset") or "").split(" + ") if d]
        known = [(d, m) for (rg, d, f), m in meta.items() if rg == region and f in fields]
        datasets = sorted(set(datasets) | {d for d, _ in known})      # 老批次记录里常没写数据集，按字段反查
        if any(P.MODEL_LIKE.search(d) for d in datasets) or set(datasets) & ASI_SPARSE:
            continue
        if any((m[1] or "").lower() == "model" for _, m in known):
            continue
        key = main
        if key not in best or (r["fit"], r["sh"]) > (best[key]["fit"], best[key]["sh"]):
            best[key] = {**r, "main": main, "fields": sorted(fields), "source_region": region,
                     "source_datasets": datasets}
    return sorted(best.values(), key=lambda r: (not set(r["source_datasets"]) & JPN_FRIENDLY, -r["fit"], -r["sh"]))


class Verifier:
    """查字段在 ASI / MINVOL1M / D1 有没有、类型是什么。online=False 时只用本地目录。"""

    def __init__(self, meta, universe="MINVOL1M", online=True, cache=None):
        self.meta, self.universe, self.online = meta, universe, online
        self.asi = {}
        for (region, ds, f), m in meta.items():
            if region == "ASI":
                self.asi.setdefault(f, (ds, m[0]))
        self.cache = cache if cache is not None else {}
        self.client = None

    def _dataset(self, ds):
        if ds in self.cache:
            return self.cache[ds]
        if not self.online:
            self.cache[ds] = {f: t for (rg, d, f), (t, *_r) in self.meta.items() if rg == "ASI" and d == ds}
            return self.cache[ds]
        if self.client is None:
            from brain_client import BrainClient  # noqa: PLC0415
            self.client = BrainClient()
            self.client.login()
        out, off = {}, 0
        while True:
            params = {"instrumentType": "EQUITY", "region": "ASI", "delay": 1, "universe": self.universe,
                      "limit": 50, "offset": off, "dataset.id": ds}
            r = None
            for attempt in range(6):
                r = self.client.get(f"{API}/data-fields", params)
                if r.status_code == 401:
                    self.client.login()
                    continue
                if r.status_code == 429:
                    time.sleep(5 + attempt * 3)
                    continue
                break
            if r is None or r.status_code != 200:
                break
            j = r.json()
            page = j.get("results") or []
            out.update({x["id"]: x.get("type") for x in page if x.get("id")})
            off += 50
            if not page or off >= j.get("count", 0):
                break
            time.sleep(0.05)
        self.cache[ds] = out
        return out

    def check(self, field, source_region, source_datasets):
        """返回 (ASI 数据集, 类型) 或 None。"""
        guesses = []
        if field in self.asi:
            guesses.append(self.asi[field][0])
        guesses += [d for d in source_datasets if d]
        for (region, ds, f) in self.meta:
            if region == source_region and f == field:
                guesses.append(ds)
        for ds in dict.fromkeys(guesses):
            if P.MODEL_LIKE.search(ds) or any(rg == "ASI" and d == ds and (m[1] or "").lower() == "model"
                                              for (rg, d, f), m in self.meta.items() if f == field):
                continue                              # ASI 这边是 model 类数据集：按规则不跑
            types = self._dataset(ds)
            if field in types:
                src_type = next((m[0] for (rg, d, f), m in self.meta.items()
                                 if rg == source_region and f == field), None)
                if src_type and types[field] and src_type != types[field]:
                    return None                       # USA 是 VECTOR、ASI 是 MATRIX 之类：vec_avg 会出错
                return ds, types[field]
        return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--name", default="asi_pp")
    ap.add_argument("--n", type=int, default=0,
                    help="每个配额日最多搬几条（默认 0 = 停用；2026-11-27 起 ASI 改走 Workshop 03 Path B，"
                         "不再搬 USA 的 alpha —— 实测搬来的字段日本稳健性 67 次全挂）")
    ap.add_argument("--per-dataset", type=int, default=4, help="同一个来源数据集每次最多几条（避免一个库挤满）")
    ap.add_argument("--reserve", type=float, default=0.6,
                    help="给 ASI 自己计划预留的配额比例（默认 0.6 = 注入最多吃掉 40%%）")
    ap.add_argument("--offline", action="store_true", help="不联网，只用本地目录核对字段（只适合预览）")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.n <= 0 and not a.dry_run:
        # 2026-11-27：实测 67 条 JPN 检查全挂（中位 0.40 / 最高 0.98 / 门槛 1.0），
        # 根因是搬来的字段大多来自 intraday_pv_feats / analyst_consensus / other455 ——
        # 不是 Workshop 03 点名的高日本覆盖库。ASI 改走 Path B（tools/asi_path_b.py），
        # 这个脚本默认停用，留着是为了以后想再试搬运时能加 --n 打开。
        log("port_to_asi 已停用（--n 0）。ASI 现在走 Workshop 03 Path B：tools/asi_path_b.py")
        return 0
    run_dir = RUNS / f"smart_{a.name}"
    plan = json.loads((run_dir / "plan.json").read_text(encoding="utf-8"))
    universe = (plan.get("settings") or {}).get("universe", "MINVOL1M")
    ported_path = run_dir / "ported.jsonl"
    ported = read_jsonl(ported_path)
    today = quota_day()
    # ── 2026-11-27 配额预留（修 ASI 长期空转的根因）──────────────────────────
    # 症状：ASI 计划里 602 个字段，cursor 一直是 0 —— 一个都没开过，110 次额度全被 inject 吃掉。
    # 原因：port_to_asi 每条注入要 FULL 模拟 ×2 版本，之后还要走调整/分组/门控/终审，
    #       一条注入实际能吃掉 8~12 次配额。20 条 = 200+ 次，直接占满 600 的日上限，
    #       ASI 自己的一阶连一次机会都没有。
    # 现在：按 daily_cap × (1 − reserve) 给注入设硬上限；默认只允许吃 40%（600 → 240 次）。
    cap = int((plan.get("daily_cap") or 600) * (1.0 - a.reserve))
    spent = sum(1 for p in ported if p.get("day") == today) * 10    # 一条注入约等于 10 次模拟
    if spent >= cap and not a.dry_run:
        log(f"注入已占 {spent} 次配额（上限 {cap}，为 ASI 计划预留 {a.reserve:.0%}），今天不再搬。")
        return 0
    room = max(0, (cap - spent) // 10) if not a.dry_run else a.n
    a.n = min(a.n, room)
    left = a.n - sum(1 for p in ported if p.get("day") == today)
    if left <= 0 and not a.dry_run:
        log(f"这个配额日（{today}）已经搬了 {a.n} 条，明天 13:00 后再搬。")
        return 0
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8")) if (run_dir / "state.json").exists() else {}
    skip = {p.get("main") for p in ported}
    skip |= {c.get("field") for c in (state.get("closed") or {}).values()}
    skip |= {f.get("field") for f in (state.get("families") or {}).values()}

    import panel  # noqa: PLC0415  复用面板的回测汇总（wave_* 和 20_batches 批次）
    log("读本地回测记录…")
    rows = panel.all_rows()
    meta, _ = panel.field_meta()
    pool = candidates(rows, meta, skip)
    log(f"符合条件的 {len(pool)} 个字段（每个字段一条）；这次最多搬 {max(left, 0) if not a.dry_run else a.n} 条")
    verifier = Verifier(meta, universe=universe, online=not a.offline)
    picked, rejected, per_ds = [], 0, {}
    for r in pool:
        if len(picked) >= (a.n if a.dry_run else left):
            break
        src_ds = r.get("source_datasets") or []
        bucket = "+".join(src_ds) or "?"
        if per_ds.get(bucket, 0) >= a.per_dataset:
            continue
        found = {f: verifier.check(f, r["source_region"], src_ds) for f in r["fields"]}
        if not all(found.values()):
            rejected += 1
            continue
        versions = [r["expr"]]
        cv = country_version(r["expr"])
        if cv and cv != r["expr"] and compact(cv):
            versions.append(cv)
        picked.append({**r, "asi_dataset": found[r["main"]][0], "asi_type": found[r["main"]][1], "versions": versions})
        per_ds[bucket] = per_ds.get(bucket, 0) + 1
    log(f"字段在 ASI 都有、类型一致的：{len(picked)} 条（{rejected} 条因为字段 ASI 没有或类型不同被跳过）")
    for p in picked:
        print(f"  {p['source_region']} {p['alpha']}  Sh {p['sh']:.2f} / Fit {p['fit']:.2f}  {p['asi_dataset']:<20} "
              f"{len(p['versions'])} 版 | {p['versions'][0][:80]}")
    if a.dry_run or not picked:
        log("--dry-run：没有下指令。" if a.dry_run else "没有可搬的。")
        return 0
    directives = run_dir / "ai" / "directives.jsonl"
    directives.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    with directives.open("a", encoding="utf-8") as fd, ported_path.open("a", encoding="utf-8") as fp:
        for p in picked:
            d = {"op": "inject", "dataset": p["asi_dataset"], "field": p["main"], "type": p["asi_type"],
                 "exprs": p["versions"], "extra_fields": [f for f in p["fields"] if f != p["main"]],
                 "note": f"从 {p['source_region']} 搬来：{p['alpha']}（Sh {p['sh']:.2f} / Fit {p['fit']:.2f}）；"
                         f"版本 1 原样{'，版本 2 外层改 country' if len(p['versions']) > 1 else ''}",
                 "by": "port_to_asi", "ts": now}
            err = P.validate_directive(d)
            if err:
                log(f"  {p['alpha']} 指令不合格：{err}，跳过")
                continue
            fd.write(json.dumps(d, ensure_ascii=False) + "\n")
            fp.write(json.dumps({"ts": now, "day": today, "main": p["main"], "source_alpha": p["alpha"],
                                 "source_region": p["source_region"], "asi_dataset": p["asi_dataset"],
                                 "exprs": p["versions"], "sharpe": p["sh"], "fitness": p["fit"]},
                                ensure_ascii=False) + "\n")
    log(f"已给 ASI 计划下 {len(picked)} 条注入指令（30 秒内读到），记录在 {ported_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
