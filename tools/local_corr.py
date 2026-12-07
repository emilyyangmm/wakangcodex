# -*- coding: utf-8 -*-
"""本地相关性：SC 本地计算 + PC 本地估计（含准确度验证）。

SC（自相关）—— 可以精确本地算
    平台 SC = 目标 alpha 的日收益 与 自己每条已提交（OS）同地区 alpha 的日收益 的相关系数，取最大。
    PnL 端点给的是累计值，先差分成日收益，只取最近 4 年（与 tools/local_sc.py 同口径）。
    PnL 仍要从平台下载，但不用排平台的 SC 队（那个常要十几分钟）。

PC（生产相关）—— 只能估计，不能代替平台读数
    PC 比的是全平台生产池，别人的收益序列拿不到。这里用「已经读到 PC 的 alpha」当参照组：
      下界  若目标与参照 R 相关 ρ，R 的 PC = c（即 R 与生产池里某条 P 相关 c），
            则 corr(目标, P) ≥ ρc − √((1−ρ²)(1−c²))。下界 > 0.70 ⇒ 目标的 PC 必定 > 0.70。
            生产池只增不减，旧读数算出的下界以后仍然成立。口径（窗口/收益定义）不一致时下界会失效，
            validate-pc 会统计「下界高于真实 PC」的次数来检查口径。
      近邻  与目标最相关的参照的 PC；加权近邻 = 相关最高 5 条按 ρ⁴ 加权。
    参照组来源：_pc*.log、30_runs/*pc*.log、smart_* 的 checks.jsonl、_pc_map_cache.json；
    回测器每读一条 PC，参照组就多一条（跑 refs --fetch 补 PnL）。

用法（项目根目录；需要联网，用 .\\py.cmd）
    .\\py.cmd tools\\local_corr.py build                    # 更新已提交列表并补齐它们的 PnL
    .\\py.cmd tools\\local_corr.py sc <alpha> ...           # 本地 SC（列出最相关的几条已提交）
    .\\py.cmd tools\\local_corr.py validate-sc [alpha ...]  # 本地 SC 与平台 SC 逐条对比，写报告
    .\\py.cmd tools\\local_corr.py refs --fetch             # 收集已知 PC 的参照组并下载 PnL
    .\\py.cmd tools\\local_corr.py pc-est <alpha> ...       # PC 本地估计
    .\\py.cmd tools\\local_corr.py validate-pc              # 参照组留一法验证 PC 估计，写报告

回测器（smart_machine.py --sc-mode auto，默认）：validate-sc 通过（≥5 条、最大差 ≤0.03）之前
只做影子对比（决策仍用平台 SC，对比记 sc_compare.jsonl）；通过后终审改用本地 SC，本地算不出才回退平台。
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "30_runs"
API = "https://api.worldquantbrain.com"
PNL_CACHE = RUNS / "_pnl_cache.json"          # 已提交 alpha 的累计 PnL（与 local_sc.py 共用）
REF_CACHE = RUNS / "_pnl_ref_cache.json"      # 参照组 / 目标的累计 PnL
SUBMITTED = RUNS / "_submitted_meta.json"     # 已提交列表 {updated, alphas: {id: {region, ppac, submitted}}}
SC_VALID = RUNS / "_local_sc_validated.json"  # validate-sc 的结论；回测器 auto 模式读它
SC_COMPARE = "sc_compare.jsonl"               # 回测器影子对比（在 smart_<name>/ 下）
YEARS = 4
MIN_OVERLAP = 60
SC_MAX_DIFF = 0.03
SC_MIN_N = 5
PC_CUTOFF = 0.70


# ── 序列与相关 ───────────────────────────────────────────────────────────
def pnl_series(payload):
    props = [p.get("name") for p in ((payload or {}).get("schema") or {}).get("properties", [])]
    if "date" not in props or "pnl" not in props:
        return None
    di, pi = props.index("date"), props.index("pnl")
    out = {str(rec[di])[:10]: float(rec[pi]) for rec in (payload.get("records") or [])
           if rec and len(rec) > max(di, pi) and rec[pi] is not None}
    return out or None


def to_returns(series, years=YEARS):
    dates = sorted(series or {})
    if dates:
        cutoff = dates[max(0, len(dates) - years * 252)]
        dates = [d for d in dates if d >= cutoff]
    out, prev = {}, None
    for d in dates:
        v = series[d]
        if prev is not None:
            out[d] = v - prev
        prev = v
    return out


def corr(a, b):
    keys = [k for k in a if k in b]
    if len(keys) < MIN_OVERLAP:
        return None
    xs = [a[k] for k in keys]
    ys = [b[k] for k in keys]
    n = len(keys)
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    return sxy / math.sqrt(sxx * syy)


def lower_bound(rho, c):
    """corr(T,R)=rho、corr(R,P)=c ⇒ corr(T,P) 的下界（三个相关矩阵须半正定）。"""
    return rho * c - math.sqrt(max(0.0, (1 - rho * rho) * (1 - c * c)))


# ── 文件 ────────────────────────────────────────────────────────────────
def _read(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class PnlStore:
    """两个缓存文件的内存视图；文件被别的进程改过就重读。"""

    def __init__(self, path):
        self.path, self.data, self.stamp, self.dirty = Path(path), {}, None, False

    def load(self):
        try:
            st = self.path.stat()
            stamp = (st.st_mtime, st.st_size)
        except OSError:
            stamp = None
        if stamp != self.stamp:
            self.data = _read(self.path, {}) if stamp else {}
            self.stamp, self.dirty = stamp, False
        return self.data

    def get(self, aid):
        return self.load().get(aid)

    def put(self, aid, series):
        self.load()[aid] = series
        self.dirty = True

    def save(self):
        if self.dirty:
            _write(self.path, self.data)
            st = self.path.stat()
            self.stamp, self.dirty = (st.st_mtime, st.st_size), False


# ── 平台 ────────────────────────────────────────────────────────────────
def _get(client, url, params=None):
    if params:
        return client._request("GET", url, params=params)
    return client._request("GET", url)


def fetch_pnl_once(client, aid):
    """单次请求，不阻塞。返回 ("ok", series) / ("wait", 秒) / ("fail", 原因)。"""
    r = _get(client, f"{API}/alphas/{aid}/recordsets/pnl")
    if r.status_code == 401:
        client.login()
        return "wait", 5
    retry = r.headers.get("Retry-After")
    if retry:
        try:
            return "wait", max(2.0, float(retry))
        except ValueError:
            return "wait", 5
    if r.status_code != 200:
        return "fail", f"HTTP {r.status_code}"
    if not (r.text or "").strip():
        return "wait", 5
    try:
        series = pnl_series(r.json())
    except ValueError:
        return "fail", "PnL 不是 JSON"
    return ("ok", series) if series else ("fail", "PnL 为空")


def fetch_pnl(client, aid, timeout=300, sleep=time.sleep):
    start = time.time()
    while True:
        status, value = fetch_pnl_once(client, aid)
        if status != "wait":
            return value if status == "ok" else None
        if time.time() - start > timeout:
            return None
        sleep(min(float(value), 20))


def refresh_submitted(client, max_age=1800, force=False, path=None):
    """已提交（OS）列表。缓存 max_age 秒；新提交的 alpha 会在下次刷新时进入比较集。"""
    path = Path(path or SUBMITTED)
    meta = _read(path, {}) or {}
    if not force and meta.get("alphas") is not None and time.time() - float(meta.get("updated") or 0) < max_age:
        return meta
    rows, off, params = [], 0, {"limit": 100, "stage": "OS", "order": "-dateSubmitted"}
    while True:
        r = _get(client, f"{API}/users/self/alphas", {**params, "offset": off})
        if r.status_code != 200 and params.get("stage"):
            params = {"limit": 100, "status": "ACTIVE"}
            continue
        if r.status_code != 200:
            raise RuntimeError(f"已提交列表 HTTP {r.status_code}")
        page = (r.json() or {}).get("results") or []
        rows += page
        off += 100
        if len(page) < 100 or off > 20000:
            break
    alphas = {}
    for x in rows:
        if not x.get("id") or not (x.get("dateSubmitted") or x.get("stage") == "OS"):
            continue        # 认不出是否已提交的一律不算（宁可让结果「不可用」，也不拿候选当比较集）
        alphas[x["id"]] = {"region": (x.get("settings") or {}).get("region"),
                           "ppac": any((c or {}).get("name") == "Power Pool Alpha"
                                       for c in x.get("classifications") or []),
                           "submitted": x.get("dateSubmitted")}
    meta = {"updated": time.time(), "alphas": alphas}
    _write(path, meta)
    return meta


def same_region(meta, region):
    return [a for a, m in (meta.get("alphas") or {}).items() if not region or not m.get("region")
            or m["region"] == region]


def missing_submitted(meta, store, region):
    data = store.load()
    return [a for a in same_region(meta, region) if a not in data]


def local_sc(target, meta, store, region, exclude=None, top=8):
    """target = 累计 PnL 序列。返回 {max, top, compared, missing}；missing>0 时结果偏低，不可用。"""
    data = store.load()
    tgt = to_returns(target)
    rows, missing = [], 0
    for aid in same_region(meta, region):
        if aid == exclude:
            continue
        s = data.get(aid)
        if s is None:
            missing += 1
            continue
        v = corr(tgt, to_returns(s))
        if v is not None:
            rows.append((v, aid))
    rows.sort(reverse=True)
    return {"max": rows[0][0] if rows and not missing else None,
            "top": [(round(v, 4), a) for v, a in rows[:top]], "compared": len(rows), "missing": missing}


def sc_validated(path=None):
    v = _read(path or SC_VALID, {}) or {}
    return bool(v.get("ok")), v


def platform_corr_value(data):
    try:
        value = float((data or {}).get("max"))
        if value == value:
            return value
    except (TypeError, ValueError):
        pass
    props = [p.get("name") for p in ((data or {}).get("schema") or {}).get("properties", [])]
    if "correlation" in props:
        ci = props.index("correlation")
        vals = [r[ci] for r in (data.get("records") or []) if len(r) > ci and isinstance(r[ci], (int, float))]
        return max(vals) if vals else None
    return None


def poll_platform(client, kind, ids, timeout=2700, log=print):
    """轮询 /correlations/{prod|self}，所有 id 一起轮，返回 {id: 值或 None}。"""
    out, next_at, start = {}, {a: 0.0 for a in ids}, time.time()
    while next_at and time.time() - start < timeout:
        now = time.time()
        for aid in [a for a, t in next_at.items() if t <= now]:
            try:
                r = _get(client, f"{API}/alphas/{aid}/correlations/{kind}")
            except Exception as exc:  # noqa: BLE001
                log(f"  {aid} 网络错误 {exc}，30 秒后再试")
                next_at[aid] = now + 30
                continue
            if r.status_code == 401:
                client.login()
                continue
            if r.headers.get("Retry-After") or (r.status_code == 200 and not (r.text or "").strip()):
                next_at[aid] = now + 15
                continue
            value = None
            if r.status_code == 200:
                try:
                    value = platform_corr_value(r.json())
                except ValueError:
                    value = None
            if value is None and r.status_code == 200 and time.time() - start < timeout:
                next_at[aid] = now + 30
                continue
            out[aid] = value
            next_at.pop(aid)
            log(f"  {aid} 平台 {kind.upper()} = {value}")
        time.sleep(3)
    for aid in next_at:
        out[aid] = None
        log(f"  {aid} 平台 {kind} 超时未出")
    return out


# ── PC 参照组 ───────────────────────────────────────────────────────────
_PC_LINE = re.compile(r"^(\w{8})\s+(?:[\d.-]+|--)\s+([\d.]+)\s")


def known_pc():
    """{alpha: pc}，后读到的覆盖先读到的。"""
    out = {}
    logs = sorted(glob.glob(str(ROOT / "_pc*.log")) + glob.glob(str(RUNS / "*pc*.log")), key=os.path.getmtime)
    for path in logs:
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            m = _PC_LINE.match(line)
            if m:
                out[m.group(1)] = float(m.group(2))
    pm = _read(RUNS / "_pc_map_cache.json", {}) or {}
    for aid, row in (pm.items() if isinstance(pm, dict) else []):
        if isinstance(row, dict) and isinstance(row.get("pc"), (int, float)):
            out[aid] = float(row["pc"])
    for path in sorted(RUNS.glob("smart_*/checks.jsonl"), key=os.path.getmtime):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                c = json.loads(line)
            except ValueError:
                continue
            if c.get("kind") == "pc" and isinstance(c.get("value"), (int, float)):
                out[c["alpha"]] = float(c["value"])
    return out


def pc_estimate(target_ret, refs, exclude=None, k=5):
    """refs = {aid: (pc, returns)}。返回下界、近邻、加权近邻。"""
    rows = []
    for aid, (pc, ret) in refs.items():
        if aid == exclude:
            continue
        rho = corr(target_ret, ret)
        if rho is not None:
            rows.append((rho, aid, pc))
    if not rows:
        return None
    rows.sort(reverse=True)
    lb = max(rows, key=lambda r: lower_bound(r[0], r[2]))
    top = [r for r in rows[:k] if r[0] > 0]
    weights = [r[0] ** 4 for r in top]
    knn = sum(w * r[2] for w, r in zip(weights, top)) / sum(weights) if top and sum(weights) > 0 else None
    return {"nn": {"alpha": rows[0][1], "rho": rows[0][0], "pc": rows[0][2]},
            "knn": knn, "lb": lower_bound(lb[0], lb[2]), "lb_from": {"alpha": lb[1], "rho": lb[0], "pc": lb[2]},
            "n": len(rows)}


def pc_call(est, rho_min=0.9):
    """二分类：FAIL（必过不了 / 很可能过不了）、PASS?（参照里没有相近的高 PC）、UNKNOWN。"""
    if est is None:
        return "UNKNOWN"
    if est["lb"] > PC_CUTOFF:
        return "FAIL"
    if est["nn"]["rho"] >= rho_min:
        return "FAIL?" if est["nn"]["pc"] > PC_CUTOFF else "PASS?"
    return "UNKNOWN"


# ── CLI ─────────────────────────────────────────────────────────────────
def _client():
    sys.path.insert(0, str(ROOT / "lib"))
    from brain_client import BrainClient  # noqa: PLC0415
    c = BrainClient()
    c.login()
    return c


def _region_of(client, aid, default="USA"):
    try:
        r = _get(client, f"{API}/alphas/{aid}")
        if r.status_code == 200:
            return ((r.json() or {}).get("settings") or {}).get("region") or default
    except Exception:  # noqa: BLE001
        pass
    return default


def _target_series(client, aid, sub_store, ref_store):
    s = sub_store.get(aid) or ref_store.get(aid)
    if s is None:
        s = fetch_pnl(client, aid)
        if s:
            ref_store.put(aid, s)
            ref_store.save()
    return s


def cmd_build(client, a):
    meta = refresh_submitted(client, force=True)
    store = PnlStore(PNL_CACHE)
    miss = [aid for aid in meta["alphas"] if aid not in store.load()]
    print(f"已提交 {len(meta['alphas'])} 条；缓存缺 {len(miss)} 条 PnL")
    for i, aid in enumerate(miss, 1):
        s = fetch_pnl(client, aid)
        if s:
            store.put(aid, s)
            print(f"  + {aid}（{len(s)} 天）")
        else:
            print(f"  ✗ {aid} 拿不到 PnL")
        if i % 20 == 0:
            store.save()
    store.save()
    return meta, store


def cmd_sc(client, a):
    meta, store = cmd_build(client, a) if a.refresh else (refresh_submitted(client), PnlStore(PNL_CACHE))
    ref = PnlStore(REF_CACHE)
    for aid in a.ids:
        region = _region_of(client, aid)
        miss = missing_submitted(meta, store, region)
        for m in miss:
            s = fetch_pnl(client, m)
            if s:
                store.put(m, s)
        store.save()
        s = _target_series(client, aid, store, ref)
        if not s:
            print(f"{aid}: 拿不到 PnL")
            continue
        r = local_sc(s, meta, store, region, exclude=aid)
        print(f"\n{aid}（{region}）本地 SC = {r['max']}（比了 {r['compared']} 条已提交，缺 {r['missing']} 条）")
        for v, other in r["top"]:
            print(f"  {v:+.4f}  {other}")


def default_validate_ids(n):
    pcs = list(known_pc())
    return pcs[::-1][:n]


def cmd_validate_sc(client, a):
    ids = a.ids or default_validate_ids(a.n)
    print(f"对比 {len(ids)} 条：{' '.join(ids)}")
    meta, store = cmd_build(client, a)
    ref = PnlStore(REF_CACHE)
    local = {}
    for aid in ids:
        region = _region_of(client, aid)
        s = _target_series(client, aid, store, ref)
        local[aid] = (region, local_sc(s, meta, store, region, exclude=aid) if s else None)
        lv = (local[aid][1] or {}).get("max")
        print(f"  {aid} 本地 SC = {'-' if lv is None else round(lv, 4)}"
              + (f"（缺 {local[aid][1]['missing']} 条已提交的 PnL）" if local[aid][1] and local[aid][1]['missing'] else ""))
    print("读平台 SC（每条常要几分钟，一起轮询）…")
    plat = poll_platform(client, "self", ids, timeout=a.timeout)
    rows, diffs = [], []
    for aid in ids:
        region, r = local[aid]
        lv, pv = (r or {}).get("max"), plat.get(aid)
        d = None if lv is None or pv is None else lv - pv
        if d is not None:
            diffs.append(d)
        rows.append((aid, region, lv, pv, d, (r or {}).get("top", [])[:1]))
    ok = len(diffs) >= SC_MIN_N and max(abs(d) for d in diffs) <= SC_MAX_DIFF
    summary = {"ok": ok, "n": len(diffs), "max_abs_diff": max((abs(d) for d in diffs), default=None),
               "mean_diff": sum(diffs) / len(diffs) if diffs else None, "threshold": SC_MAX_DIFF,
               "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
               "rows": [{"alpha": r[0], "local": r[2], "platform": r[3]} for r in rows]}
    if ok or not (SC_VALID.exists() and _read(SC_VALID, {}).get("ok")):
        _write(SC_VALID, summary)
    lines = [f"# 本地 SC 与平台 SC 对比 · {summary['ts']}", "",
             f"有效对比 {len(diffs)} 条；最大差 {summary['max_abs_diff']}；平均差 {summary['mean_diff']}。"
             f"通过线：≥{SC_MIN_N} 条且最大差 ≤{SC_MAX_DIFF}。结论：**{'通过' if ok else '未通过'}**。", "",
             "| alpha | 地区 | 本地 SC | 平台 SC | 差 | 本地最相关的已提交 |", "|---|---|---:|---:|---:|---|"]
    for aid, region, lv, pv, d, top in rows:
        f = lambda v: "-" if v is None else f"{v:.4f}"
        lines.append(f"| `{aid}` | {region} | {f(lv)} | {f(pv)} | {f(d)} | {top[0][1] if top else '-'} |")
    lines += ["", "通过后回测器（--sc-mode auto）终审改用本地 SC；未通过时继续用平台 SC，只做影子对比。"]
    out = ROOT / "40_analysis" / f"local_sc_validation_{datetime.now():%Y%m%d_%H%M}.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[2:3]))
    print(f"报告：{out}")


def load_refs(client=None, fetch=False):
    pcs = known_pc()
    sub, ref = PnlStore(PNL_CACHE), PnlStore(REF_CACHE)
    out, missing = {}, []
    for aid, pc in pcs.items():
        s = sub.get(aid) or ref.get(aid)
        if s is None and fetch and client is not None:
            s = fetch_pnl(client, aid)
            if s:
                ref.put(aid, s)
                print(f"  + {aid}（PC {pc:.4f}，{len(s)} 天）")
        if s is None:
            missing.append(aid)
            continue
        out[aid] = (pc, to_returns(s))
    ref.save()
    return out, missing, pcs


def cmd_refs(client, a):
    refs, missing, pcs = load_refs(client, fetch=a.fetch)
    print(f"已知 PC {len(pcs)} 条；有 PnL 的参照 {len(refs)} 条；缺 PnL {len(missing)} 条"
          + ("（加 --fetch 下载）" if missing and not a.fetch else ""))


def cmd_pc_est(client, a):
    refs, _, _ = load_refs(client, fetch=False)
    sub, ref = PnlStore(PNL_CACHE), PnlStore(REF_CACHE)
    for aid in a.ids:
        s = _target_series(client, aid, sub, ref)
        est = pc_estimate(to_returns(s), refs, exclude=aid) if s else None
        if not est:
            print(f"{aid}: 没有可比的参照或拿不到 PnL")
            continue
        nn = est["nn"]
        print(f"{aid}: 判断 {pc_call(est)} · 下界 {est['lb']:.3f}（来自 {est['lb_from']['alpha']}）· "
              f"近邻 {nn['alpha']} ρ={nn['rho']:.3f} PC={nn['pc']:.3f} · 加权近邻 {est['knn'] and round(est['knn'], 3)}"
              f" · 参照 {est['n']} 条")


def validate_pc(refs):
    """留一法。返回逐条结果与汇总（纯计算，便于离线测试）。"""
    rows = []
    for aid, (pc, ret) in refs.items():
        est = pc_estimate(ret, refs, exclude=aid)
        if est:
            rows.append({"alpha": aid, "pc": pc, "nn_rho": est["nn"]["rho"], "nn_pc": est["nn"]["pc"],
                         "knn": est["knn"], "lb": est["lb"], "call": pc_call(est)})
    def mae(key, sub=None):
        xs = [abs(r[key] - r["pc"]) for r in (sub or rows) if r[key] is not None]
        return sum(xs) / len(xs) if xs else None
    close = [r for r in rows if r["nn_rho"] >= 0.9]
    calls = {}
    for r in rows:
        truth = "FAIL" if r["pc"] > PC_CUTOFF else "PASS"
        calls.setdefault(r["call"], {"FAIL": 0, "PASS": 0})[truth] += 1
    return rows, {"n": len(rows), "mae_nn": mae("nn_pc"), "mae_knn": mae("knn"),
                  "close_n": len(close), "mae_nn_close": mae("nn_pc", close),
                  "lb_violations": sum(1 for r in rows if r["lb"] > r["pc"] + 0.02), "calls": calls}


def cmd_validate_pc(client, a):
    refs, missing, pcs = load_refs(client, fetch=a.fetch)
    rows, s = validate_pc(refs)
    f = lambda v: "-" if v is None else f"{v:.3f}"
    ts = datetime.now().astimezone().isoformat(timespec="seconds")
    lines = [f"# PC 本地估计 · 留一法验证 · {ts}", "",
             f"已知 PC {len(pcs)} 条，有 PnL 的 {len(refs)} 条（缺 {len(missing)} 条），验证 {s['n']} 条。", "",
             "| 指标 | 值 |", "|---|---:|",
             f"| 近邻估计的平均误差 | {f(s['mae_nn'])} |",
             f"| 加权近邻的平均误差 | {f(s['mae_knn'])} |",
             f"| 有 ρ≥0.9 近邻的条数 | {s['close_n']} |",
             f"| 其中近邻估计的平均误差 | {f(s['mae_nn_close'])} |",
             f"| 下界高于真实 PC（>0.02）的次数 | {s['lb_violations']}（应为 0；不为 0 说明口径与平台不一致） |", "",
             "| 判断 | 真实 >0.70 | 真实 ≤0.70 |", "|---|---:|---:|"]
    for call in ("FAIL", "FAIL?", "PASS?", "UNKNOWN"):
        c = s["calls"].get(call, {"FAIL": 0, "PASS": 0})
        lines.append(f"| {call} | {c['FAIL']} | {c['PASS']} |")
    lines += ["", "FAIL = 下界已超 0.70；FAIL?/PASS? = 有 ρ≥0.9 的参照，按它的 PC 判断；UNKNOWN = 参照里没有相近的。",
              "能用来预筛的前提：FAIL 一栏里真实 ≤0.70 的为 0，且 FAIL? 一栏里真实 ≤0.70 的很少。",
              "", "| alpha | 真实 PC | 下界 | 近邻 ρ | 近邻 PC | 加权近邻 | 判断 |", "|---|---:|---:|---:|---:|---:|---|"]
    for r in sorted(rows, key=lambda r: -r["pc"]):
        lines.append(f"| `{r['alpha']}` | {r['pc']:.4f} | {f(r['lb'])} | {f(r['nn_rho'])} | {f(r['nn_pc'])} | "
                     f"{f(r['knn'])} | {r['call']} |")
    out = ROOT / "40_analysis" / f"pc_estimate_validation_{datetime.now():%Y%m%d_%H%M}.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[:12]))
    print(f"报告：{out}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="更新已提交列表并补齐 PnL")
    p = sub.add_parser("sc", help="本地 SC")
    p.add_argument("ids", nargs="+")
    p.add_argument("--refresh", action="store_true", help="先强制刷新已提交列表")
    p = sub.add_parser("validate-sc", help="本地 SC 与平台 SC 对比")
    p.add_argument("ids", nargs="*")
    p.add_argument("--n", type=int, default=8, help="不给 id 时取最近读过 PC 的 N 条")
    p.add_argument("--timeout", type=int, default=2700)
    p = sub.add_parser("refs", help="收集 PC 参照组")
    p.add_argument("--fetch", action="store_true")
    p = sub.add_parser("pc-est", help="PC 本地估计")
    p.add_argument("ids", nargs="+")
    p = sub.add_parser("validate-pc", help="PC 估计留一法验证")
    p.add_argument("--fetch", action="store_true", help="先下载缺的参照 PnL")
    a = ap.parse_args(argv)
    client = None if a.cmd == "validate-pc" and not a.fetch else _client()
    {"build": cmd_build, "sc": cmd_sc, "validate-sc": cmd_validate_sc, "refs": cmd_refs,
     "pc-est": cmd_pc_est, "validate-pc": cmd_validate_pc}[a.cmd](client, a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
