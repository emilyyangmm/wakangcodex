# -*- coding: utf-8 -*-
"""Smart Machine：USA/D1 智能回测器（取代 overnight_machine + alpha_machine 的投递与判定层）。

一个进程 = 守护 + 调度 + 判定，不再靠子进程反复重启。

和旧机器的区别（复盘见 40_analysis/smart_machine_20261123.md）
  投递  滚动补槽：每条模拟单独投递，任何一条结束立刻补下一条，槽位不再等最慢的一条。
  回执  404 / 超时 / 网络中断有上限：先按完整表达式+设置查 BRAIN 历史对账，查不到记 UNVERIFIED，
        绝不无限等待（旧机器 11-22 04:44 → 11-23 09:28 空转 29 小时）。
  PC    FULL 确认后读 /correlations/prod（不占模拟槽），只读不淘汰。PC>0.70 时只上 WorkBuddy 实测有效的杠杆：
        同族零占用兄弟字段、STATISTICAL 中性化、细分组；每个杠杆都读 PC 并写 pc_effects.jsonl。
        PC 只在终审当硬门（同时读 SC、逐年 Sharpe、平台硬项）。终审只差相关性 ⇒ 加一次「不同词干」的腿
        （同族腿实测压不动），仍不过交 WorkBuddy。
  分支  分组/门控按历史命中率（UCB）只挑少数几个，不再每个种子铺 28+44 条。
  伪影  |Sharpe|>5、|Fitness|>4、持仓<100 直接隔离并写黑名单建议。
  先验  同数据集长期零种子 ⇒ 跳过剩余字段（PC 不参与封库）。
  配额  每日上限按全部投递条数算（--daily-cap，默认 4800；WorkBuddy 另有 200）。
  批量  一次 POST 最多 --batch 条（默认 10 = 平台上限），平台按次算槽：一批只占 1 槽；父模拟完成后按 children 顺序拆开读。
  取消  单批超过 30 分钟（SIM_CANCEL_AFTER）未完成就对 location 发 DELETE，主动释放槽位（课程纪律）。
  额度  每次投递读响应头 X-Ratelimit-Remaining，真实剩余写进 state["ratelimit"]，不靠本地自己数。
  AI    脚本跑量，AI 在三个节点做判断，从不阻塞投递（协议见 foundation/ai_loop.md）：
        ① 开数据集前读 ai/briefs/<数据集>.json：语义分族（替代词干）、排除字段、追加一阶形态；
           没有简报就用默认规则，并提前在 ai/requests/ 里写下请求。
        ② 近失种子写 handoff_seeds.jsonl 交 WorkBuddy；它的单变量实测通过 lever_result 写回。
        ③ 每晚复盘（tools/smart_ai.py review）后写 ai/directives.jsonl：排除/跳过/优先数据集、
           注入实验、关停或启用调法、暂停、调槽位。脚本每 30 秒读一次，逐条执行并回执。

纪律（AGENTS.md / 用户 2026-11-23）
  只开一个主脚本：启动时同时占用 .overnight_machine.lock / .alpha_machine.lock / .smart_machine.lock，
  旧主脚本在跑就拒绝启动。默认 6 槽（WorkBuddy 另有 2 槽），上限 8。
  只做回测与核验，从不调用提交接口。

用法（项目根目录）
  .\\py.cmd tools\\smart_machine.py --build                        # 只建计划并预览，不触网
  .\\py.cmd -u tools\\smart_machine.py --run --slots 6              # 正式跑（先收旧在途回执）
  .\\py.cmd tools\\smart_machine.py --status                       # 看进度与候选
产物
  30_runs/smart_<name>/   plan.json state.json progress.json families.jsonl checks.jsonl
                          candidates.jsonl candidates.md handoff_seeds.jsonl blacklist_suggestions.txt
  30_runs/wave_sm_<name>/ jobs.jsonl results.jsonl（与 wave 格式一致，可被全局判重复用）
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.worldquantbrain.com"

# --- project imports (离线测试会替换这一段) ---
for _p in (ROOT, ROOT / "lib", ROOT / "tools", ROOT / "foundation"):
    try:
        if str(_p) not in sys.path:
            sys.path.insert(0, str(_p))
    except Exception:  # noqa: BLE001
        pass
import smart_policy as P  # noqa: E402
from jobkey import UnparseableExpression, effective_settings, job_key, tokenize  # noqa: E402
from stage1 import BASE, make_cases  # noqa: E402
import wave  # noqa: E402
import local_corr as LC  # noqa: E402
# 字段池的四层防撞车 + 排序（唯一实现在 lib/pool_rules.py，tools/free_fields.py 也用它）
from pool_rules import (dataset_blacklist, dataset_hit_rates, field_priority,  # noqa: E402
                        pc_blacklist, traversed_dead_fields)
# --- end project imports ---

POLL_SECONDS = 4             # 主循环空闲间隔
IDLE_POLL = 60               # 计划跑完后的待命轮询间隔（重读 plan.json / 免费清单）
RELOAD_PLAN_EVERY = 120      # 运行中重读 plan.json 的间隔（外部补字段后自动吃进来）
SIM_FIRST_POLL = 15          # 投递后首次轮询
# 2026-11-26 按《如何充分利用回测资源》课程改（用户要求）：
# 课程口径「拿到 parent location 后超过 30 分钟还没结果就 DELETE」——省的不是服务器，是自己：
# 复杂表达式 / 慢 region 跑到一两个小时，最后返回的仍是超时，那一两个小时槽位等于全空转。
SIM_CANCEL_AFTER = 1800      # 30 分钟：对 location 发 DELETE，主动释放槽位
SIM_SOFT_TIMEOUT = 1800      # 超过即查历史对账（与取消同时刻）
SIM_HARD_TIMEOUT = 3600      # DELETE 后仍没清干净：强制 UNVERIFIED 释放槽位
MISSES_BEFORE_RECONCILE = 3  # 连续 404 次数
CHECK_TIMEOUT = {"pc": 2700, "sc": 2700, "sc_local": 1800, "yearly": 300, "detail": 900, "submit_check": 2700}
LONG_CHECK = ("pc", "sc", "submit_check")   # 平台异步算、可能十几分钟才有值：只按超时放弃

# ── 2026-11-28 用户定：PC 查不到就冷却，不要对着墙撞 ──────────────────────────
# 实测：/correlations/prod 常年 200+空 body（P22），而旧代码每 15~30 秒重试一次、
# 一直撞到 45 分钟超时。既浪费请求配额（每分钟 30 次的限流），也把 pc_effects 刷成空账。
# 新规则：
#   ① 连续空 body 达到 PC_BLANK_GIVE_UP 次 ⇒ 判定「这条的 PC 现在读不到」，停手；
#   ② 该 alpha 进入 PC_COOLDOWN 秒（默认 30 分钟）的冷却期，期间不再请求；
#   ③ 冷却结束后才允许再试一次（探针），仍然空 ⇒ 再冷却，指数退避（30→60→120 分钟封顶）。
PC_BLANK_GIVE_UP = 6          # 连续空 body 几次就收手（约 6×15s ≈ 1.5 分钟的无用请求）
PC_COOLDOWN = 1800            # 首次冷却 30 分钟
PC_COOLDOWN_MAX = 7200        # 封顶 2 小时
# 在查 PC 之前必须先满足：SC 已经算出来（本地或平台）+ 这条 alpha 是 FULL 模式。
# 用户 2026-11-28：先自检 SC 且全 FULL，再去查 PC —— 否则会在不该查的条上白花请求。

# 一阶等 yearly 的宽限（秒）。平台对 yearly-stats 限流很凶，一阶 5 条 × 几十个家族会积压
# 一百多个检查，而 _poll_checks 每轮只处理 4 个 —— 不放行就会把所有家族一起拖住（2026-11-26 实测）。
YEARLY_GRACE = 90
SC_AUDIT_EVERY = 5           # 本地 SC 模式下每 5 次终审仍读一次平台 SC 做核对
STALL_WARN = 1200            # 20 分钟无任何回执 ⇒ 告警
STALL_ALERT = 3600           # 60 分钟 ⇒ 写 ALERT.txt
MAX_REPOSTS = 2
# 🔴 2026-11-28 新增（用户审查）：投递后「按历史对账」的等待窗口。
# 原来是 3 次 × 120 秒 = **6 分钟**就判定「平台没收到」并重投，而 SIM_SOFT_TIMEOUT 是 30 分钟。
# 慢模拟（实测有 15 分钟以上的）会被当成没投成 ⇒ 重复投递、重复扣额度。
# 证据：smart_usa_d1_sweet + smart_usa_d1_ra 的 families.jsonl 里，
# **558 组「同一表达式 + 同一 FULL 模式」对应了不同 alpha id**（其中一条同表达式 5 个 alpha），
# 平台并不去重同 payload —— 原注释「同 payload 平台会去重」是错的。
RECON_WINDOW = 2100          # 35 分钟 > SIM_SOFT_TIMEOUT，宁可多等也不重复烧额度
HISTORY_PAGES = 3            # 对账时翻 3 页（300 条）历史，别被新 alpha 冲掉

# 🔴 2026-11-28（用户 P2：B3 配额空转）：429 必须指数退避，不能「投一次→被打回→立刻再投」。
# 实测证据：30_runs/_events.jsonl 里 throttled 共 19953 次，
#   sm_usa_d1_sweet 10114 + sm_asi_pp 9829（两个 worker 各占一半，在互相抢并发槽），
#   11-26 21:00 ~ 11-27 08:00 每小时稳定 1500 次 ≈ 每 2.4 秒一次。
# 成因是 `_fill()` 先把 posted 置 True 再 break，主循环按「有进展」只 sleep(1)，
# 于是一整夜都在做无效请求。退避改成 10/20/40/80/160/300 秒，一小时最多 ~12 次。
THROTTLE_BACKOFF_BASE = 10   # 429 退避起点（秒）
THROTTLE_BACKOFF_MAX = 300   # 退避封顶（秒）
MAX_BATCH = 10               # 平台单次批量模拟上限 10 条
# 同一批的设置必须「兼容」：平台实测拒收混了 QUICK/FULL 的批量
# （"Multi-simulations require compatible settings: multiple values for simulation_mode"）。
# 默认只允许 decay / 中性化 不同；平台再报别的字段，就自动加进 state["batch_strict"]。
BATCH_LOOSE = ("decay", "neutralization")
QUOTA_CUT_HOUR = 13          # 平台每日配额按北京时间 13:00 分界（用户 2026-11-24）
QUOTA_TZ_HOURS = 8
# 自动交 WorkBuddy：主回测器调了很久（FULL ≥ AUTO_WB_MIN_FULL 条）仍没过终审的
# 🔴 2026-11-28 用户定：**PC_UNKNOWN 不再自动交 WorkBuddy**。
# 它只是「终审读数没出齐」（PC/SC/逐年还没回来），机器自己能读、而且不占模拟槽，
# 交过去只会浪费 WorkBuddy 的 2 个槽位去拉一个读数。留在本计划的 handoff_seeds 里即可，
# 等 _pc_ready / 冷却重试把读数补上，它会自己走进 READY / SUBMITTABLE / NEAR。
AUTO_WB_VERDICTS = ("NEAR", "FINAL_FAIL", "EXHAUSTED")
AUTO_WB_MIN_FULL = 3            # 2026-11-28（Claude 审查）：6 → 3。近失族上已跑 12 条 FULL
                                # 才交出去，那 9 条基本是白烧额度；3 条足以判方向。
AUTO_WB_SHARPE, AUTO_WB_FITNESS = 1.4, 0.8      # NEAR 以外的结论，最好的那条至少要到这个水平
# 2026-11-24 实测（tools/multisim_test.py）：平台按「次」算槽，一个批量模拟只占 1 槽；
# 5 条一批 1.4~1.8 分钟，单条 2.9 分钟。
# 2026-11-26 按课程改：一次请求带满 10 个 children（平台上限 10），配 N 个卡槽就是 N×10 条。
# 课程原话「single 是一条一条来，multi 一次带 10 个 children，配 8 个卡槽一次能推 80 条」。


# ── 小工具 ───────────────────────────────────────────────────────────
def _blocked_pair(peer, machine):
    """双字段配对前的准入：配对字段不能黑名单、不能被 AI 排除、不能已在闭环里。

    为什么单独检查：配对字段不占主字段的位置，但一样会烧配额，
    且若它本身是死字段，整条 spread 都会是垃圾。
    """
    f = peer.get("field")
    if f in wave.load_blacklist() or f in machine.ai["exclude_fields"]:
        return True
    if peer.get("dataset") in machine.ai["skip_datasets"]:
        return True
    return any(c.get("field") == f and c.get("dataset") == peer.get("dataset")
               for c in machine.state["closed"].values())


def iso(ts=None):
    return datetime.fromtimestamp(ts if ts is not None else time.time()).astimezone().isoformat(
        timespec="seconds")


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _json_safe(obj):
    """把 NaN / ±Infinity 递归换成 None。

    🔴 2026-11-28 修（Claude 审查）：save_json 原来用 allow_nan=False 但只重试
    PermissionError/OSError —— NaN 抛的是 ValueError，直接冒泡打断 step()，整个 worker 死掉。
    平台偶尔会给 NaN 的 sharpe/margin（字段全空、除零），这类数据不该弄死进程。
    这里在源头清一遍：float 非有限 → None；dict/list/tuple 递归。
    """
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return obj


def save_json(path, data):
    """原子写 JSON。Windows 上 os.replace 偶尔被占用（杀毒/索引/另一个进程在读）会抛
    PermissionError: [WinError 5]，原来直接冒泡把整个 step() 打断。

    2026-11-28：昨夜 03:34 和 07:55 各崩一次 progress.json，worker 直接死掉、整夜停摆。
    根因在这里不是调用方 —— 所有 save_json 调用都受影响，所以在源头重试。
    重试 3 次（间隔 0.3/0.8 秒）仍失败就放弃，让调用方继续跑（下次循环还会写）。
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".tmp")
    data = _json_safe(data)          # NaN → None，避免 ValueError 打断进程
    last = None
    for attempt in range(3):
        try:
            with pending.open("w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=1, allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
            pending.replace(path)
            return True
        except (PermissionError, OSError, ValueError) as error:
            last = error
            if attempt < 2:
                time.sleep(0.3 if attempt == 0 else 0.8)
    # 彻底写不进去：清掉 tmp，不让它下次干扰，然后静默放弃
    try:
        pending.unlink(missing_ok=True)
    except OSError:
        pass
    print(f"[warn] save_json 放弃写入 {path.name}: {type(last).__name__}: {last}", flush=True)
    return False


def append_jsonl(path, row):
    """追加一行 JSONL。NaN 清洗 + 占用重试（append 原来完全没有重试）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(_json_safe(row), ensure_ascii=False, allow_nan=False) + "\n"
    last = None
    for attempt in range(3):
        try:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
            return True
        except (PermissionError, OSError) as error:
            last = error
            if attempt < 2:
                time.sleep(0.3 if attempt == 0 else 0.8)
    print(f"[warn] append_jsonl 放弃写入 {path.name}: {type(last).__name__}: {last}", flush=True)
    return False


def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def simulation_url(location):
    if not location:
        return None
    url = urljoin(f"{API}/simulations/", location)
    parts = urlparse(url)
    if (parts.scheme == "https" and parts.netloc == urlparse(API).netloc
            and parts.path.startswith("/simulations/") and parts.path.rstrip("/") != "/simulations"):
        return url
    return None


def parse_time(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def condense_detail(data):
    """GET /alphas/{id} → 判定需要的最小集合（margin 换成 bp）。"""
    metrics = (data or {}).get("is") or {}
    margin = P.num(metrics.get("margin"))
    checks = {}
    for check in metrics.get("checks") or []:
        if check.get("name"):
            checks[check["name"]] = [check.get("result"), check.get("value"), check.get("limit")]
    return {"mode": ((data or {}).get("settings") or {}).get("simulationMode"),
            "code": ((data or {}).get("regular") or {}).get("code"),
            "sharpe": P.num(metrics.get("sharpe")), "fitness": P.num(metrics.get("fitness")),
            "turnover": P.num(metrics.get("turnover")),
            "margin_bp": None if margin is None else round(margin * 10000, 3),
            "long": metrics.get("longCount"), "short": metrics.get("shortCount"), "checks": checks,
            "settings": (data or {}).get("settings") or {}, "color": (data or {}).get("color"), "status": (data or {}).get("status")}


def schema_column(payload, name):
    props = [p.get("name") for p in ((payload or {}).get("schema") or {}).get("properties") or []]
    return props.index(name) if name in props else None


# ── 主体 ─────────────────────────────────────────────────────────────
class SmartMachine:
    def __init__(self, name, client, *, root=ROOT, slots=6, daily_cap=4800, max_open=None, batch=1,
                 clock=time.time, sleep=time.sleep, log=print, reuse_index=None, locks=(), sc_mode="auto"):
        self.name, self.client, self.root = name, client, Path(root)
        self.runs = self.root / "30_runs"
        self.run_dir = self.runs / f"smart_{name}"
        self.wave_dir = self.runs / f"wave_sm_{name}"
        self.slots, self.daily_cap = slots, daily_cap
        self.batch = max(1, min(int(batch or 1), MAX_BATCH))
        # 槽位 × 批量 越大，要同时推进的字段家族越多，否则在途填不满
        self.max_open = max_open or max(10, self.slots * self.batch // 2 + 6)
        self.clock, self.sleep, self.log, self.locks = clock, sleep, log, list(locks)
        self._last_beat = 0.0
        self.sc_mode_arg = sc_mode
        self._pnl_sub = LC.PnlStore(self.runs / "_pnl_cache.json")
        self._pnl_failed = set()
        self._beat(force=True)
        self.plan = read_json(self.run_dir / "plan.json")
        if not self.plan:
            raise ValueError(f"找不到计划 {self.run_dir / 'plan.json'}，先运行 --build")
        self.settings = self.plan["settings"]
        self.profile = P.set_profile(self.plan.get("profile") or "regular")
        if self.plan.get("daily_cap"):                   # 计划里写的每日上限优先（多个计划分 5000）
            self.daily_cap = int(self.plan["daily_cap"])
        self.state = read_json(self.run_dir / "state.json") or self._new_state()
        self.auto_wb_min_full = AUTO_WB_MIN_FULL
        self.free_info = {}
        self.free_set, self.free_queue, self._free_by_ds = set(), [], {}
        self._pair_pool = {}                          # 双字段配对的字段池缓存（按数据集）
        self._plan_mtime = 0.0                        # plan.json 的修改时间（变了就重读）
        self._plan_checked = 0.0                      # 上次检查 plan.json 的时间
        self.state.setdefault("batches", {})          # 批量模拟：{bid: {jobs, phase, url, sent_at, ...}}
        self.state.setdefault("solo", [])             # 批量被 400 拒过的作业：改为单独投，找出问题那条
        self.state["seq"].setdefault("batch", 0)
        self.state.setdefault("free_cursor", 0)       # 免费字段队列（Alphas = 0）推进到哪
        self.state.setdefault("free_opened", [])
        self.jobs, self.by_key, self.results = {}, {}, {}
        for job in read_jsonl(self.wave_dir / "jobs.jsonl"):
            self.jobs[job["job"]] = job
            if job.get("jobkey"):
                self.by_key[job["jobkey"]] = job["job"]
        for row in read_jsonl(self.wave_dir / "results.jsonl"):
            self.results[row["job"]] = row
        self._load_free_list()
        self._migrate_quota()
        self._beat(force=True)
        self.reuse = dict(reuse_index if reuse_index is not None else wave._global_done_index())
        self._beat(force=True)
        self._history = (0.0, [])
        self._last_save = 0.0
        self.dirty = True
        band = self.plan.get("band") or list(P.TVR_BAND)
        self.ctx = {"band": tuple(band), "theme_weight": self.plan.get("theme_weight", 0.5),
                    # 地区要进 ctx：进终审的本地门槛按地区分（USA=1.0/0.5，小池=0.8/0.3），
                    # 见 smart_policy.FINAL_MIN_SMALL 的实证。
                    "region": self.settings.get("region") or "USA",
                    "base_decay": self.settings.get("decay", 4),
                    "base_neutralization": self.settings.get("neutralization", "SUBINDUSTRY"),
                    # 一阶已经是 FULL 时，CONFIRM 阶段投的作业和一阶完全一样（同 expr 同 settings），
                    # 会被 job_key 判重挡住。smart_policy._after_first 据此跳过 CONFIRM 直接终审。
                    "first_is_full": str(self.settings.get("simulationMode") or "").upper() == "FULL",
                    "arms": self.state["arms"], "group_k": 4, "gate_k": 3,
                    "legs_for": self._legs_for, "dataset_fields": self._dataset_fields,
                    "brief_for": self._brief, "expr_ok": self._expr_ok}
        self.ai_dir = self.run_dir / "ai"
        for sub in ("briefs", "requests"):
            (self.ai_dir / sub).mkdir(parents=True, exist_ok=True)
        self.ai = self.state.setdefault("ai", {})
        for key, value in (("dir_offset", 0), ("skip_datasets", {}), ("exclude_fields", {}),
                           ("priority", []), ("opened_idx", []), ("paused", False), ("slot_cap", None),
                           ("disabled", []), ("enabled", []), ("lever_stats", {}), ("lever_by_dataset", {}),
                           ("requested", []), ("handoff_done", {}), ("bad_briefs", {})):
            self.ai.setdefault(key, value)
        self._briefs, self._last_ai = {}, -1e9
        self._sync_disabled()
        self.wave_dir.mkdir(parents=True, exist_ok=True)
        spec = self.wave_dir / "spec.json"
        if not spec.exists():
            save_json(spec, {"tag": f"sm_{name}", "region": self.settings.get("region") or "USA",
                             "universe": self.settings["universe"],
                             "delay": self.settings.get("delay", 1), "theme": "smart_machine",
                             "settings": self.settings,
                             "note": "作业设置逐条记录在 jobs.jsonl 的 settings 字段"})

    # ---------------------------------------------------------------- 状态
    def _new_state(self):
        return {"version": 1, "name": self.name, "created": iso(self.clock()), "cursor": 0,
                "families": {}, "closed": {}, "datasets": {},
                "arms": {k: list(v) for k, v in (self.plan.get("arm_priors") or {}).items()},
                "pending": [], "inflight": {}, "checks": {}, "attempts": {}, "seed_bank": {},
                "batches": {}, "solo": [],
                "seq": {"job": 0, "family": 0, "batch": 0}, "counters": {"posted": {}, "paid": {}},
                "ceiling": {"value": None, "until": 0}, "skipped": {},
                "last_progress": self.clock(), "stall_alerted": 0}

    def _save_state(self, force=False):
        now = self.clock()
        if force or (self.dirty and now - self._last_save >= 10) or now - self._last_save >= 60:
            # 2026-11-27 修：Windows 上 os.replace 偶尔被占用（杀毒/索引/另一个进程在读），
            # 抛 PermissionError: [WinError 5] 拒绝访问 —— 昨晚 23:00 和 09:08 各一次，
            # 整个 step() 被异常打断，那两轮等于白跑。
            # 现在写失败只重试一次，再失败就跳过（下次循环还会写），绝不让它冒泡打断跑批。
            for attempt in (1, 2):
                try:
                    save_json(self.run_dir / "state.json", self.state)
                    self._last_save, self.dirty = now, False
                    return
                except PermissionError:
                    if attempt == 2:
                        self._event("state_save_blocked", attempt=attempt)
                        return
                    self.sleep(1)
                except OSError as error:
                    self._event("state_save_error", detail=f"{type(error).__name__}: {error}"[:120])
                    return

    def _today(self):
        return time.strftime("%Y-%m-%d", time.localtime(self.clock()))

    def _quota_day(self, ts=None):
        """配额日：北京时间 13:00 到次日 13:00 记为同一天（标签取开始那天的日期）。"""
        tz = timezone(timedelta(hours=QUOTA_TZ_HOURS))
        t = self.clock() if ts is None else ts
        return datetime.fromtimestamp(t - QUOTA_CUT_HOUR * 3600, tz).strftime("%Y-%m-%d")

    def _quota_window_start(self):
        tz = timezone(timedelta(hours=QUOTA_TZ_HOURS))
        day = datetime.strptime(self._quota_day(), "%Y-%m-%d").replace(tzinfo=tz)
        return (day + timedelta(hours=QUOTA_CUT_HOUR)).timestamp()

    def _migrate_quota(self):
        """旧版按本地 0 点计数；换成 13 点分界时，按结果时间重算本配额日已投了多少。"""
        if self.state.get("quota_rule") == "bj13":
            return
        start, day = self._quota_window_start(), self._quota_day()
        n = sum(1 for r in self.results.values()
                if r.get("status") != "REUSED" and (r.get("sim") or r.get("alpha"))
                and (parse_time(r.get("ts")) or 0) >= start)
        n += sum(1 for jid in self.state["inflight"] if jid not in self.results)
        for kind in ("posted", "paid"):
            self.state["counters"][kind][day] = n
        self.state["quota_rule"] = "bj13"
        self.dirty = True

    def _count(self, kind):
        return self.state["counters"][kind].get(self._quota_day(), 0)

    def _event(self, kind, **fields):
        row = {"ts": iso(self.clock()), "kind": kind, "tag": f"sm_{self.name}", **fields}
        append_jsonl(self.runs / "_events.jsonl", row)
        self.log(f"[{row['ts'][11:19]}] {kind} " + " ".join(f"{k}={v}" for k, v in fields.items()))

    def _ratelimit(self, response):
        """从响应头读真实剩余额度（X-Ratelimit-Limit / -Remaining / -Reset），不靠本地自己数。

        课程纪律：平台只在剩余低于 1000 时前端才提示「You are 987 simulations away…」，
        读响应头能提前知道，也避免「跨天重复回测 / multi 的 children 也计数」把额度算错。
        """
        headers = getattr(response, "headers", None) or {}
        remaining = P.num(headers.get("X-Ratelimit-Remaining"))
        if remaining is None:
            return
        limit = P.num(headers.get("X-Ratelimit-Limit"))
        prev = (self.state.get("ratelimit") or {}).get("remaining")
        self.state["ratelimit"] = {"remaining": int(remaining), "limit": limit,
                                   "reset": P.num(headers.get("X-Ratelimit-Reset")),
                                   "at": self.clock()}
        if remaining > 0:      # 额度回来了：清掉「休眠到 X」的标记，下一轮正常投
            self.state.pop("quota_sleep_logged", None)
            self.state.pop("quota_sleep_until", None)
        self.dirty = True
        if prev is None or abs(prev - remaining) >= 200:   # 变化明显才记一条，不刷日志
            self._event("ratelimit", remaining=int(remaining), limit=limit)

    def _progress(self):
        self.state["last_progress"] = self.clock()
        self.dirty = True

    # ---------------------------------------------------------------- 作业
    def _family_settings(self, family):
        if family.get('base_settings'):
            return family['base_settings']
        for jid in family.get('jobs',[]):
            if jid in self.jobs and self.jobs[jid].get('settings'):
                family['base_settings']=dict(self.jobs[jid]['settings'])
                return family['base_settings']
        return self.settings

    def _create_job(self, family, case):
        settings = effective_settings(self._family_settings(family), case.get("settings"))
        expr = case["expr"]
        try:
            key = job_key(expr, settings, "REGULAR")
        except UnparseableExpression:
            key = None
        if key and key in self.by_key:
            return self.by_key[key]
        self.state["seq"]["job"] += 1
        jid = f"sm_{self.name}-{self.state['seq']['job']:06d}"
        job = {"job": jid, "tag": family["id"], "jobkey": key, "family": family["id"],
               "stage": case.get("stage") or family["stage"], "settings": settings,
               "free": self._is_free_expr(expr, settings),
               "case": {**case, "dataset": family["dataset"],
                        "fields": [family["field"]] + list(case.get("extra_fields") or []),
                        "field_type": family.get("type")}}
        append_jsonl(self.wave_dir / "jobs.jsonl", job)
        self.jobs[jid] = job
        if key:
            self.by_key[key] = jid
        if key is None:
            self._record(job, "PERMANENT", detail="表达式无法切分，按判重协议不投递")
        elif key in self.reuse:
            hit = self.reuse[key]
            self._record(job, "REUSED", reuse_from={**hit, "jobkey": key},
                         **{k: hit.get(k) for k in ("alpha", "sharpe", "fitness", "turnover")})
        elif wave.load_blacklist() & set(job["case"]["fields"]):
            self._record(job, "BLACKLISTED", detail="字段黑名单")
        else:
            self.state["pending"].append(jid)
        self.dirty = True
        return jid

    def _record(self, job, status, **fields):
        row = {"job": job["job"], "tag": job["tag"], "jobkey": job["jobkey"], "status": status,
               "stage": job["stage"], "ts": iso(self.clock()), **fields}
        append_jsonl(self.wave_dir / "results.jsonl", row)
        self.results[job["job"]] = row
        if status == "OK" and row.get("alpha") and job.get("jobkey"):
            self.reuse[job["jobkey"]] = {k: row.get(k) for k in ("alpha", "sharpe", "fitness", "turnover")}
            self.reuse[job["jobkey"]]["batch"] = self.wave_dir.name
        self.state["inflight"].pop(job["job"], None)
        # 2026-11-24：一阶入围要用「近两年 Sharpe」（P._after_first 的救援通道），
        # 所以一阶出结果就顺手把逐年拉回来。只是读，不占模拟槽。
        if status == "OK" and row.get("alpha") and job.get("stage") == "FIRST":
            self._request_check("yearly", row["alpha"], job["family"])
        self._progress()

    def _row(self, jid):
        job, res = self.jobs[jid], self.results.get(jid, {})
        case = job["case"]
        yearly = (self.state["checks"].get(f"yearly:{res.get('alpha')}") or {}).get("value")
        from tools.anomaly_audit import evidence
        return {"anomaly_audit": evidence(self.root, res), "checks": res.get("checks") or [], "job": jid, "expr": case["expr"], "settings": case.get("settings") or {},
                "mechanism": case.get("mechanism"), "stage": job["stage"],
                "control": case.get("control"), "arm": case.get("arm"), "sibling": case.get("sibling"),
                "yearly": yearly,
                **{k: res.get(k) for k in ("status", "alpha", "sharpe", "fitness", "turnover",
                                           "margin_bp", "long", "short")}}

    # ---------------------------------------------------------------- 家族
    def _active(self):
        return [f for f in self.state["families"].values() if f["status"] == "ACTIVE"]

    def _dataset(self, name):
        return self.state["datasets"].setdefault(name, {"fields": 0, "seeds": 0, "pc": []})

    def _skip_reason(self, field, free=False):
        """返回跳过原因（None = 可以开）。free=True 时按免费池的宽松阈值判库干涸。"""
        from dataset_supply import primary_signal_field
        if self.plan.get('campaign_datasets') and field['dataset'] not in self.plan['campaign_datasets']:
            return 'OUTSIDE_CAMPAIGN'
        if not primary_signal_field(field['field']):
            return 'IDENTIFIER_NOT_NUMERIC_SEED'
        if field["field"] in wave.load_blacklist():
            return "BLACKLIST"
        if field["field"] in self.ai["exclude_fields"]:
            return "AI_EXCLUDE"
        if field["dataset"] in self.ai["skip_datasets"]:
            return "AI_SKIP_DATASET"
        if self.plan.get('theme_required'):
            from theme_catalog import allows
            if not allows(self.root,self.settings,[field['field']],self.clock()):
                return 'THEME_NOT_VERIFIED'
        brief = self._brief(field["dataset"])
        if brief and brief.get("skip"):
            return "AI_SKIP_DATASET"
        if brief and field["field"] in {e["field"] for e in brief.get("exclude") or []}:
            return "AI_EXCLUDE"
        if any(c.get("field") == field["field"] and c.get("dataset") == field["dataset"]
               and (not self.plan.get('campaign_id') or c.get('campaign_id')==self.plan['campaign_id'])
               for c in self.state["closed"].values()):
            return "ALREADY_DONE"
        if self.plan.get('campaign_id'):return None  # Old probe failures do not certify the new campaign as dry.
        return P.dataset_blocked(self._dataset(field["dataset"]), free=free)

    def _retry_cooled_pc(self):
        """冷却到期的 PC：重新排一次请求（用户 2026-11-28「隔一段时间再查」）。

        背景：_pc_blank 连续空 body 6 次后会把检查 _finish_check(check, None) 结案并进冷却，
        但**没有任何东西会唤醒它** —— _after_shape 只在阶段流转时跑，不是定时器。
        没有这个轮询，那些族会永远停在 PC_UNKNOWN（且 PC_UNKNOWN 已不再交 WorkBuddy），
        等于整族没人管。这里每次循环看一眼冷却表，到期且仍未判读的，补一次请求。
        """
        cool = self.state.get("pc_cooldown") or {}
        if not cool:
            return
        now = self.clock()
        # probing 的条目默认不放回 ready（避免每轮重复触发），但要看住它别永久卡住：
        # 探测超过 PROBE_MAX_WAIT 还没结果（既没值也没进新冷却），就清掉标记让它重来。
        PROBE_MAX_WAIT = 1800
        for a, v in list(cool.items()):
            if v.get("probing") and now - v.get("probe_at", now) > PROBE_MAX_WAIT:
                v.pop("probing", None)
                v.pop("probe_at", None)
                v["until"] = now                    # 立刻可再探测
                self._event("pc_probe_timeout", alpha=a, round=v.get("rounds"))
        ready = [(a, v) for a, v in cool.items()
                 if now >= v.get("until", 0)
                 and not v.get("probing")
                 and (self.state["checks"].get(f"pc:{a}") or {}).get("value") is None]
        for alpha, info in ready[:1]:                      # 一次只补一个，别抢限流
            check = self.state["checks"].get(f"pc:{alpha}")
            if check is not None and check.get("value") is not None:
                cool.pop(alpha, None)                      # 已经有读数，冷却表清掉
                continue
            # 🔴 2026-11-28 第三轮修（Claude 审查，这是死锁）：
            # 上一版先把 info["until"] 推到 now+30min，再去重排检查 ——
            # 检查一跑 _pc_ready 就看见「冷却中」，立刻 _finish_check(None)，
            # 于是重试一次都没真正发出请求，PC 永远读不到。
            #
            # 现在：用 probing 标记放行这一次，**不动 until**。
            # 探测失败由 _pc_blank 按 rounds+1 自己延长冷却（那本来就是它的职责）；
            # 探测成功则 value 落地、下一轮把冷却条目清掉。
            info["probing"] = True
            info["probe_at"] = now          # 记下探测时间，用于超时放开
            if check is not None:
                check.update(done=False, value=None, blank=0, tries=0,
                             created=now, next_at=now)
            else:
                # family=None 是安全的：_request_check 只用它做溯源标记，不参与请求
                self._request_check("pc", alpha, None)
            self._event("pc_retry", alpha=alpha, round=info.get("rounds"))
            self.dirty = True

    def _score_handoffs(self):
        """机器验收：WorkBuddy 说 done 的那些，拿它交的 best 重读平台读数并打分。

        为什么由回测器做（2026-11-28，用户 + Claude 审查）
            WorkBuddy done 时只交 best（alpha id）和一段叙述。它**不给自己打分** ——
            否则「成功没有」就成了 AI 的自评，用户看不出真假。
            回测器有 API session，能读 /alphas/{id}（含 is.checks / PC / SC），
            用同一套 final_verdict 算出 after，再和交接时记的 before 比 ⇒ 客观结论。

        2026-11-28 第二轮修正（Claude 审查发现）：
          ① 队列路径必须用 self.runs（不然测试会读写生产队列，和刚修好的污染同类）；
          ② PC/SC 读不到时判 AWAIT_PC，**绝不判成功** —— 未提交 alpha 的 PC 恒 PENDING；
          ③ 判失败要有退避，不能每 4 秒重试一次；
          ④ 记录「判的是哪个 best」，best 变了要重判（WorkBuddy 可以二次交更好的）。
        成本：只读详情，不投模拟、不占槽。每轮最多验 2 条。
        """
        try:
            import wb_queue  # noqa: PLC0415
            qpath = self.runs / "workbuddy_queue.jsonl"      # ① 用本计划的路径
            items = wb_queue.state(qpath)
        except Exception:  # noqa: BLE001
            return
        now = self.clock()
        tried = self.state.setdefault("wb_score_tries", {})
        todo = []
        for x in items.values():
            if x.get("status") != "done" or not x.get("best"):
                continue
            aid, best = x["alpha"], x["best"]
            if x.get("judge") and x.get("judged_best") == best:
                continue                                     # ④ 同一个 best 已判过
            slot = tried.get(aid) or {}
            if slot.get("best") != best:                     # best 变了：重置计数
                slot = {"best": best, "n": 0, "next_at": 0}
            if now < slot.get("next_at", 0):
                continue                                     # ③ 退避中
            todo.append((x, slot))
        todo.sort(key=lambda t: t[1].get("n", 0))            # 试得少的先来
        for item, slot in todo[:2]:
            aid, best = item["alpha"], item["best"]
            slot["n"] = slot.get("n", 0) + 1
            slot["next_at"] = now + min(60 * (2 ** (slot["n"] - 1)), 1800)   # ③ 60s→…→30min
            tried[aid] = slot
            try:
                r = self.client.get(f"{API}/alphas/{best}")
                if r.status_code != 200:
                    continue
                data = r.json() or {}
                detail = condense_detail(data)
                isx = data.get("is") or {}
                checks = {c.get("name"): [c.get("result"), c.get("value"), c.get("limit")]
                          for c in (isx.get("checks") or []) if c}
                detail["checks"] = checks
                pc = self._read_pc_for_score(best, checks)   # ② 按 _pc_ready/冷却规则读
                sc = self._read_sc_for_score(best, checks)
                v = P.final_verdict(detail, pc, sc, None)
                after = {"sh": P.num(isx.get("sharpe")), "fit": P.num(isx.get("fitness")),
                         "tvr": P.num(isx.get("turnover")), "pc": pc, "sc": sc,
                         "fails": v.get("fails") or [], "status": v.get("status")}
                before = item.get("before") or {}
                verdict = wb_queue.record_verdict(aid, best, before, after,
                                                  result=str(item.get("result") or ""),
                                                  path=qpath)
                self._event("wb_scored", family=aid, alpha=best, verdict=verdict,
                            before_fails=before.get("fails"), after_fails=after.get("fails"),
                            pc=pc, sc=sc)
                if verdict == "AWAIT_PC":
                    tried[aid]["n"] = max(0, tried[aid]["n"] - 1)   # 没判成，不算一次失败
                    tried[aid]["next_at"] = now + 600
            except Exception as error:  # noqa: BLE001  单条失败不影响主循环
                self._event("wb_score_failed", family=aid, alpha=best,
                            detail=f"{type(error).__name__}: {error}"[:120])

    # ── 判分用的相关性读数（2026-11-28 第三轮，Claude 审查）──────────────────
    # 判分**只当消费者**：需要 PC/SC 就调 _request_check 排进统一队列，
    # 让既有的冷却、空 body 计数、限流退避统一管；有值了下一轮再判。
    # 第一版自己 GET 了一次（_read_pc_for_score），绕开了 _pc_ready 的 FULL/SC 前置、
    # 不登记 blank 计数、也不进冷却 —— 等于规则只管主流程、判分走旁路。
    CORR_LINE = 0.70

    def _corr_for_score(self, alpha, check_name, kind, checks):
        """取相关性读数给判分用。三级来源，前两级都不发请求：

        ① **本机 state["checks"]** —— 回测器自己读到的值存在这里（pc:<alpha>.value）。
           这是最重要的一条：未提交 alpha 在平台 checks 里恒 PENDING，
           而本机的检查对象才是真正拿到读数的地方。第一版漏了这级 ⇒ 永远 AWAIT_PC
           （Claude 审查：读到之后下一轮还是找不到值，只会不断重新排请求）。
        ② **平台详情里的 checks** —— PASS/FAIL/WARNING 只要带值就用。
        ③ 都没有：排进统一检查队列（走既有的冷却 / blank 计数 / 限流退避）。
        """
        # ① 本机检查对象
        own = self.state["checks"].get(f"{kind}:{alpha}") or {}
        if own.get("value") is not None:
            val = P.num(own.get("value"))
            if val is not None:
                return val
        # ② 平台详情
        item = (checks or {}).get(check_name)
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            val = P.num(item[1])
            if val is not None:
                return val
        # ③ 排进统一队列
        # 用户可在单个 run 目录放置 PAUSE_PC_CHECKS，暂缓平台 PC 请求；
        # 本地已缓存或 Alpha 详情中已有的值仍可读取。
        if kind == "pc" and (self.run_dir / "PAUSE_PC_CHECKS").exists():
            return None
        if not own or own.get("done"):
            self._request_check(kind, alpha, None)
        return None

    def _read_pc_for_score(self, alpha, checks):
        return self._corr_for_score(alpha, "PROD_CORRELATION", "pc", checks)

    def _read_sc_for_score(self, alpha, checks):
        # 本地 PnL 现算优先（零请求）；这一步不依赖 sc_local 检查是否存在 ——
        # WorkBuddy 调出来的 best 从没走过本机的终审流程，靠检查存在与否永远拿不到。
        try:
            val = self._local_sc_now(alpha)
            if val is not None:
                return val
        except Exception as error:  # noqa: BLE001
            # 不能静默：本地 SC 出错的典型原因是属性名写错（self.settings 之类），
            # 那样会让每条都悄悄变成 AWAIT_PC，查都没处查。
            self._event("sc_local_score_failed", alpha=alpha,
                        detail=f"{type(error).__name__}: {error}"[:160])
        return self._corr_for_score(alpha, "SELF_CORRELATION", "sc", checks)

    def _local_sc_now(self, alpha):
        """对任意 alpha 现算本地 SC（PnL 缓存 + 已提交池），不依赖检查状态。"""
        try:
            import local_corr as LC  # noqa: PLC0415
            meta = LC.refresh_submitted(self.client, max_age=1800,
                                        path=self.runs / "_submitted_meta.json")
            region = self.settings.get("region") or "USA"
            pool = [a for a in LC.same_region(meta, region) if a not in self._pnl_failed]
            for aid in [a for a in pool if self._pnl_sub.get(a) is None][:3]:
                status, value = LC.fetch_pnl_once(self.client, aid)
                if status == "ok":
                    self._pnl_sub.put(aid, value)
            self._pnl_sub.save()
            if any(self._pnl_sub.get(a) is None and a not in self._pnl_failed for a in pool):
                return None                    # 池子还没补齐，下次再说
            if self._pnl_sub.get(alpha) is None:
                status, series = LC.fetch_pnl_once(self.client, alpha)
                if status != "ok":
                    return None
                self._pnl_sub.put(alpha, series)
            res = LC.local_sc(self._pnl_sub.get(alpha), meta, self._pnl_sub, region, exclude=alpha)
            return res.get("max") if res.get("compared") else None
        except Exception:  # noqa: BLE001
            return None

    def _top_up(self):
        self._refill_free()
        if self.plan.get("injection_only"):
            return False
        fields = self.plan["fields"]
        opened_idx = set(self.ai["opened_idx"])
        opened = False
        while True:
            pending = set(self.state["pending"])
            busy = [f for f in self._active() if not self._blocked(f, pending)
                    and f["stage"] not in ("PC_WAIT", "FINAL_WAIT")]      # 等 PC/终审读数的不占模拟槽
            if len(busy) >= self.max_open or self._postable() >= 2 * self.slots * self.batch:
                break
            if self._quota_left() <= 0:              # 额度用完：改跑 Alphas = 0 字段，13:00 额度恢复后自动切回
                if not self._open_free():
                    break
                opened = True
                continue
            if self.ai["priority"]:
                idx, from_priority = self.ai["priority"][0], True
            elif self.state["cursor"] < len(fields):
                idx, from_priority = self.state["cursor"], False
            else:
                # 2026-11-26 修：付费计划跑完但额度还没用完时，原来直接 break，
                # 导致 worker 报 finished 退出（实测 18:29:35 停摆，额度还剩 2855/4200，
                # 免费池 2449 个 Alphas=0 字段一个都没动）。
                # 「计划跑完」和「额度用完」是两个独立条件，免费池必须挂在两者之上：
                # 付费字段没了就转免费池，免费池也空了才真结束。
                if not self._open_free():
                    break
                opened = True
                continue
            field = fields[idx]
            if from_priority:
                self.ai["priority"].pop(0)
            else:
                self.state["cursor"] += 1
            if idx in opened_idx:
                continue
            opened_idx.add(idx)
            self.ai["opened_idx"].append(idx)
            reason = self._skip_reason(field)
            if reason:
                self.state["skipped"][reason] = self.state["skipped"].get(reason, 0) + 1
                self.dirty = True
                continue
            self._open_family(field)
            opened = True
        self._prefetch_briefs()
        return opened

    def _prefetch_briefs(self, ahead=5):
        """提前给后面 5 个数据集写简报请求，AI 有时间在脚本开到它之前写好。"""
        fields, seen = self.plan["fields"], []
        order = [fields[i] for i in self.ai["priority"]] + fields[self.state["cursor"]:]
        for field in order:
            if field["dataset"] not in seen:
                seen.append(field["dataset"])
            if len(seen) >= ahead:
                break
        for family in self._active():
            if family["dataset"] not in seen:
                seen.append(family["dataset"])
        for dataset in seen:
            self._request_brief(dataset)

    def _open_family(self, field, *, stage="FIRST", cases=None, note=None):
        self.state["seq"]["family"] += 1
        fid = f"f{self.state['seq']['family']:05d}"
        family = {"id": fid, "field": field["field"], "dataset": field["dataset"],
                  "type": field.get("type", "MATRIX"), "alphas": field.get("alphas"),
                  "source": field.get("source"), "stage": stage, "status": "ACTIVE",
                  "jobs": [], "stage_jobs": [], "opened": iso(self.clock()),
                  "base_settings": dict(self.settings)}
        if self.plan.get('campaign_id'):family['campaign_id']=self.plan['campaign_id']
        brief = self._brief(field["dataset"])
        family["brief"] = bool(brief)
        family["semantic_family"] = P.family_of(field["field"], brief)
        if note:
            family["note"] = note
        self.state["families"][fid] = family
        if cases is None:
            # Power Pool / ASI：一阶截面排名改用 group_rank(..., country)。
            # 官方 Workshop 03：全局 pan-Asia rank 会把日本股系统性压低 ⇒ LOW_ASI_JPN_SHARPE 必挂。
            first_group = "country" if P.prof("max_ops") else None
            base = [{"expr": c["expr"], "mechanism": c.get("mechanism"), "probe": c.get("probe")}
                    for c in make_cases([(field["dataset"], field["field"], family["type"],
                                          field.get("alphas"))], group=first_group,
                                        mode='hkg' if self.settings.get('region')=='HKG' and self.plan.get('first_probe_mode')=='hkg' else 'fast')]
            base += P.brief_shapes(brief, field["field"], family["type"])
            # 2026-11-27 修：Power Pool 的 first_shapes 原来【每条都会重复一个已有一阶形态】。
            # power_pool 的 first_shapes[0] 是 group_rank({w},country)，而 make_cases 传了
            # group="country" 时第一条 rank 已经就是 group_rank(...,country) —— 同一条表达式投两遍，
            # 平台按 payload 去重返回同一个 alpha，等于白花一次额度（[[verify-the-swept-variable]]）。
            # 这里按表达式去重，只保留首次出现。
            seen_expr = {c["expr"] for c in base}
            w = P.wrapped_field(field["field"], family["type"])
            for i, t in enumerate(P.prof("first_shapes", ())):
                expr = t.replace("{w}", w)
                if expr in seen_expr:
                    continue
                seen_expr.add(expr)
                base.append({"expr": expr, "mechanism": f"pp_shape{i}", "probe": f"pp_shape{i}"})
            # 双字段 L0（2026-11-26）：同数据集内找反义配对，走一条【不同宏观骨架】。
            # 不打 additional 探针 —— 用 pair_spread 替换最弱的 ts_std22 位（已删除），
            # 所以一阶仍然是 6 条，只是其中一条从「单字段时序」换成「双字段价差」。
            # 前提：配对字段必须同数据集 + 都 MATRIX + 都不在 used/blacklist（ATOM 要求，U7）。
            # 2026-11-26 用户定：免费池（Alphas=0）不搞配对 —— 免费池图的是「跑得多、不停」，
            #   配对要额外核两个字段都在零名单里，逻辑复杂且容易把整条判成付费，不值当。
            if not family.get("free_pool") and not self._free_only(family):
                peer = P.pair_peer(field["field"], self._dataset_fields(field["dataset"]))
                if peer and not _blocked_pair(peer, self):
                    expr, mech = P.pair_cases(field["field"], peer["field"], family["type"])[0]
                    family["pair_peer"] = peer["field"]
                    base.append({"expr": expr, "mechanism": mech, "probe": "pair_spread",
                                 "extra_fields": [peer["field"]]})
            cases = [{**c, "settings": {}, "stage": "FIRST", "control": False} for c in base]
        self._start_stage(family, stage, cases)
        return family

    def _start_stage(self, family, stage, cases):
        if P.prof("max_ops"):                            # Power Pool：≤8 个算子、≤3 个字段，超了不投
            keep = [c for c in cases if P.pp_ok(c["expr"])]
            if len(keep) < len(cases):
                family["pp_dropped"] = family.get("pp_dropped", 0) + len(cases) - len(keep)
            cases = keep
        if self._free_only(family) and not any(c.get("research_experiment") for c in cases):
            keep = [c for c in cases if self._is_free_expr(c["expr"], effective_settings(self.settings, c.get("settings")))]
            if keep and len(keep) < len(cases):
                family["free_dropped"] = family.get("free_dropped", 0) + len(cases) - len(keep)
                cases = keep
        family["stage"] = stage
        ids = [self._create_job(family, {**case, "stage": stage}) for case in cases]
        family["stage_jobs"] = ids
        family["jobs"] += [j for j in ids if j not in family["jobs"]]
        self.dirty = True

    def _first_yearly_ready(self, family):
        """一阶要等逐年 Sharpe 回来才判 —— 2026-11-24 起一阶入围带「近两年」通道。

        2026-11-26 补（实测卡死）：平台对 `yearly-stats` 限流很凶，一阶 5 条 × 几十个家族
        会瞬间积压一百多个检查，而 `_poll_checks(budget=4)` 每轮只处理 4 个 ——
        35 个家族全在干等，实测卡了 20+ 分钟一个 verdict 都不出。
        yearly 只是「近两年通道」的辅助数据，拿不到就退回只看全期 Sharpe 的老逻辑，
        所以这里给 `YEARLY_GRACE` 秒宽限：超过就放行，不拿它阻塞整个家族。
        """
        now = self.clock()
        for jid in family["stage_jobs"]:
            alpha = (self.results.get(jid) or {}).get("alpha")
            if not alpha:
                continue
            check = self.state["checks"].get(f"yearly:{alpha}")
            if check and not check["done"] and now - check["created"] <= YEARLY_GRACE:
                return False
        return True

    def _advance(self):
        moved = False
        for family in list(self._active()):
            stage = family["stage"]
            if stage in P.SLOT_STAGES:
                if not all(self.results.get(j, {}).get("status") in P.TERMINAL
                           for j in family["stage_jobs"]):
                    continue
                if stage == "FIRST" and not self._first_yearly_ready(family):
                    continue
                rows = [self._row(j) for j in family["stage_jobs"]]
                if family.get("research_experiment"):
                    self._close(family, {"verdict":"EXPERIMENT_COMPLETE", "reason":"AI指定的受控FULL实验回执已齐；交调度比较，不自动展开固定参数网格", "handoff":False})
                    moved = True
                    continue
                decision = P.decide(family, rows, self.ctx)
                if stage == "FIRST" and decision.get("verdict") != "INCOMPLETE":
                    stats = self._dataset(family["dataset"])
                    stats["fields"] += 1
                    stats["seeds"] += int(decision.get("next") == "CONFIRM")
            elif stage in ("PC_WAIT", "FINAL_WAIT"):
                # 迁移旧版的前置 PC_WAIT：不等 PC，直接进入有限结构调优。
                if stage == "PC_WAIT" and not family.get("pc_phase") and family.get("pc_rows"):
                    for key in family.get("wait", []):
                        check = self.state["checks"].get(key)
                        if check and not check["done"]:
                            self._finish_check(check, None)
                    decision = P.after_pc(family, {}, self.ctx)
                    self._apply(family, decision)
                    moved = True
                    continue
                waits = [self.state["checks"][c] for c in family.get("wait", [])]
                if not all(c["done"] for c in waits):
                    continue
                if stage == "PC_WAIT":
                    family.setdefault("pp_checks", {}).update(
                        {c["alpha"]: c["value"] for c in waits if c["kind"] == "submit_check"})
                    decision = P.after_pc(family, {c["alpha"]: c["value"] for c in waits if c["kind"] == "pc"},
                                          self.ctx)
                else:
                    decision = P.after_final(family, self._final_verdicts(family), self.ctx)
            else:
                continue
            self._apply(family, decision)
            moved = True
        return moved

    def _final_verdicts(self, family):
        out = {}
        for alpha in family.get("final_rows", {}):
            value = lambda kind: (self.state["checks"].get(f"{kind}:{alpha}") or {}).get("value")
            sc = value("sc_local")
            local_check = self.state["checks"].get(f"sc_local:{alpha}") or {}
            local = local_check.get("local") or {}
            from sc_refresh import pool_fingerprint
            meta = read_json(self.runs / "_submitted_meta.json", {})
            region = self.settings.get("region")
            expected = len([a for a in LC.same_region(meta, region) if a != alpha])
            try:
                fresh_sc = 0 <= self.clock()-datetime.fromisoformat(local_check.get("finished", "")).timestamp() < 21600
                fresh_detail = 0 <= self.clock()-datetime.fromisoformat((self.state["checks"].get(f"detail:{alpha}") or {}).get("finished", "")).timestamp() < 21600
                fresh_pool = 0 <= self.clock()-float(meta.get("updated") or 0) < 1800
            except (TypeError, ValueError):
                fresh_sc = fresh_detail = fresh_pool = False
            current_detail = value("detail") or {}
            if not (fresh_sc and fresh_detail and fresh_pool and current_detail.get("status") == "UNSUBMITTED" and current_detail.get("color") != "RED" and local_check.get("done") and expected > 0 and local_check.get("expected") == expected and local.get("compared") == expected and local.get("unfetched") == 0 and local.get("uncomparable") == 0 and local_check.get("pool_fingerprint") == pool_fingerprint(meta, region)):
                sc = None
            detail = value("detail")
            extra = value("submit_check")
            if detail and extra:                          # 提交检查里有 Robust Universe / 日本稳健性
                detail = {**detail, "checks": {**(detail.get("checks") or {}), **extra}}
            if detail:
                from tools.anomaly_audit import attach
                source = family.get('final_rows', {}).get(alpha) or {}
                detail = attach(self.runs.parent, dict(detail, alpha=alpha, expr=source.get('expr'),
                    settings={**self._family_settings(family), **(source.get('settings') or {})}))
            out[alpha] = P.final_verdict(detail, value("pc"), sc, value("yearly"))
        return out

    def _apply(self, family, decision):
        for arm, ok in decision.get("arm_updates", []):
            stat = self.state["arms"].setdefault(arm, [0, 0])
            stat[0] += 1
            stat[1] += int(ok)
        if decision.get("dataset_pc") is not None:
            self._dataset(family["dataset"])["pc"].append(round(decision["dataset_pc"], 4))
        for effect in decision.get("pc_effects", []):
            append_jsonl(self.run_dir / "pc_effects.jsonl", {"ts": iso(self.clock()), "source": "machine", **effect})
            self._lever_result(effect.get("lever"), effect.get("pc_before"), effect.get("pc_after"),
                               "machine", family["dataset"])
        if decision.get("bank"):
            bank = self.state.setdefault("seed_bank", {}).setdefault(family["dataset"], [])
            if all(b["field"] != decision["bank"]["field"] for b in bank):
                bank.append(decision["bank"])
        if "verdict" in decision:
            self._close(family, decision)
            return
        family["stage"] = decision["next"]
        if "cases" in decision:
            self._start_stage(family, decision["next"], decision["cases"])
        for effect in decision.get("pp_effects", []):
            append_jsonl(self.run_dir / "pp_fixes.jsonl", {"ts": iso(self.clock()), **effect})
        if decision.get("pc_request"):
            family["wait"] = [self._request_check("pc", a, family["id"]) for a in decision["pc_request"]]
            if P.prof("early_check"):        # Power Pool：同时读提交检查（日本稳健性 / Robust Universe）
                family["wait"] += [self._request_check("submit_check", a, family["id"])
                                   for a in decision["pc_request"]]
        if decision.get("check_request"):
            family["wait"] = [self._request_check("submit_check", a, family["id"])
                              for a in decision["check_request"]]
        if decision.get("final_request"):
            kinds = self._final_kinds()
            family["wait"] = [self._request_check(kind, a, family["id"])
                              for a in decision["final_request"]
                              for kind in kinds]
        self._event("stage", family=family["id"], field=family["field"], stage=family["stage"])
        self.dirty = True

    def _dataset_fields(self, dataset):
        """同数据集字段目录（优先查 fields.sqlite 全库，退回计划快照）。

        2026-11-26 修：plan 的 dataset_fields 是【建计划时的快照】，只收录计划内的字段
        （实测 analyst4 只留 88 个，而全库有 1324 个）⇒ 双字段配对在这些库里几乎找不到反义对。
        配对只是「借用」同库另一个字段，那个字段本来就不必在计划里，所以改成查全库。
        这不改计划的跑批顺序，也不增加主字段，只是把配对候选的范围还原成「整库」。
        """
        cached = self._pair_pool.get(dataset)
        if cached is not None:
            return cached
        cols = self.root / "foundation" / "fields.sqlite"
        if cols.is_file():
            try:
                with closing(sqlite3.connect(cols.as_uri() + "?mode=ro", uri=True)) as db:
                    rows = db.execute(
                        "SELECT ds, field, type, cov, alphas, users FROM fields "
                        "WHERE region=? AND ds=? AND type IN ('MATRIX','VECTOR')",
                        (self.settings.get("region") or "USA", dataset)).fetchall()
                if rows:
                    out = [{"dataset": r[0], "field": r[1], "type": r[2],
                            "cov": r[3], "alphas": r[4], "users": r[5]} for r in rows]
                    self._pair_pool[dataset] = out
                    return out
            except sqlite3.Error:
                pass
        catalog = self.plan.get("dataset_fields") or {}
        if dataset in catalog:
            self._pair_pool[dataset] = catalog[dataset]
            return catalog[dataset]
        own = [f for f in self.plan["fields"] if f["dataset"] == dataset]
        seen = {f["field"] for f in own}
        return own + [f for f in self._free_by_ds.get(dataset, []) if f["field"] not in seen]

    def _legs_for(self, family):
        """加腿候选：同数据集、不同语义族（同族腿 us454/us455 实测压不动 PC）。
        语义族来自 AI 简报，没有简报才退回词干。已确认种子优先（PC 低、Sharpe 高），不够再取未测字段。"""
        dataset, me = family["dataset"], family["field"]
        brief = self._brief(dataset)
        mine = {P.family_of(me, brief), P.family_of(family.get("active_field") or me, brief)}
        excluded = {e["field"] for e in (brief or {}).get("exclude") or []}
        blocked = wave.load_blacklist() | set(self.ai["exclude_fields"]) | excluded | {me}

        def clash(fam, fams):
            return any(P.same_signal(fam, other, brief) for other in fams)

        bank = [b for b in self.state.get("seed_bank", {}).get(dataset, [])
                if b["field"] not in blocked and not clash(P.family_of(b["field"], brief), mine)]
        bank.sort(key=lambda b: (b.get("pc") is None, b.get("pc") or 0, -(b.get("sharpe") or 0)))
        legs, used = [], set(mine)
        for b in bank:
            fam = P.family_of(b["field"], brief)
            if len(legs) >= 2 or clash(fam, used):
                continue
            used.add(fam)
            legs.append({"field": b["field"], "expr": b["expr"], "source": "seed", "pc": b.get("pc")})
        if self._free_only(family):
            legs = [leg for leg in legs if leg["field"] in self.free_set]
        taken = blocked | {leg["field"] for leg in legs}
        for field in self._dataset_fields(dataset):
            if self._free_only(family) and field["field"] not in self.free_set:
                continue
            if len(legs) >= P.LEG_MAX:
                break
            fam = P.family_of(field["field"], brief)
            if field["field"] not in taken and not clash(fam, used):
                used.add(fam)
                legs.append({"field": field["field"], "source": "raw", "pc": None,
                             "expr": P.wrapped_field(field["field"], field.get("type", "MATRIX"))})
                taken.add(field["field"])
        return legs

    # ---------------------------------------------------------------- AI 节点
    def _brief(self, dataset):
        """读 ai/briefs/<数据集>.json（按修改时间缓存）。无效简报只告警一次，按没有简报处理。"""
        path = self.ai_dir / "briefs" / f"{dataset}.json"
        if not path.exists():
            return None
        mtime = path.stat().st_mtime
        cached = self._briefs.get(dataset)
        if cached and cached[0] == mtime:
            return cached[1]
        try:
            brief = json.loads(path.read_text(encoding="utf-8"))
            brief = {k: v for k, v in brief.items() if not str(k).startswith("_")}
            errors = P.validate_brief(brief, {f["field"] for f in self._dataset_fields(dataset)} or None)
        except ValueError as error:
            brief, errors = None, [f"JSON 解析失败：{error}"]
        if errors:
            if self.ai["bad_briefs"].get(dataset) != mtime:
                self.ai["bad_briefs"][dataset] = mtime
                self._event("brief_invalid", dataset=dataset, errors="；".join(errors)[:300])
            brief = None
        elif dataset in self.ai["bad_briefs"]:
            self.ai["bad_briefs"].pop(dataset)
        if brief:
            self._event("brief_loaded", dataset=dataset, families=len(brief.get("families") or {}),
                        shapes=len(brief.get("shapes") or []), exclude=len(brief.get("exclude") or []))
        self._briefs[dataset] = (mtime, brief)
        return brief

    def _request_brief(self, dataset):
        if dataset in self.ai["requested"] or (self.ai_dir / "briefs" / f"{dataset}.json").exists():
            return
        fields = [dict(f) for f in self._dataset_fields(dataset)]
        catalog = self.root / "foundation" / "field_meta.sqlite"
        if catalog.is_file():
            try:
                with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as db:
                    meta = {row[0]: row[1:] for row in db.execute(
                        "SELECT field, description, category, subcategory, date_cov, created FROM field_meta "
                        "WHERE region='USA' AND dataset=?", (dataset,))}
                for f in fields:
                    d = meta.get(f["field"])
                    if d:
                        f.update(description=d[0], category=d[1], subcategory=d[2], date_cov=d[3], created=d[4])
            except sqlite3.Error:
                pass
        stats = self._dataset(dataset)
        save_json(self.ai_dir / "requests" / f"{dataset}.json", {
            "dataset": dataset, "requested": iso(self.clock()),
            "planned_fields": [f["field"] for f in self.plan["fields"] if f["dataset"] == dataset],
            "history": {"fields_tested": stats["fields"], "seeds": stats["seeds"], "pc": stats["pc"][-10:]},
            "default_families": dict(Counter(P.family_of(f["field"]) for f in fields)),
            "fields": fields,
            "how_to": "写 ai/briefs/<数据集>.json，格式见 foundation/ai_loop.md；"
                      ".\\py.cmd tools\\smart_ai.py brief <数据集> 可生成草稿"})
        self.ai["requested"].append(dataset)
        self._event("brief_request", dataset=dataset, fields=len(fields))

    def _sync_disabled(self):
        self.ctx["disabled"] = set(self.ai["disabled"]) - set(self.ai["enabled"])
        self.ctx["enabled"] = set(self.ai["enabled"])
        self.ctx["lever_by_dataset"] = self.ai["lever_by_dataset"]

    def _lever_result(self, lever, before, after, source, dataset=None):
        before, after = P.num(before), P.num(after)
        if before is None or after is None or not lever:
            return
        buckets = [self.ai["lever_stats"]]
        if dataset and lever in P.AUTO_LEVERS:
            buckets.append(self.ai["lever_by_dataset"].setdefault(dataset, {}))
        for bucket in buckets:
            stat = bucket.setdefault(lever, {"n": 0, "drop": 0.0, "pass": 0, "sources": {}})
            stat["n"] += 1
            stat["drop"] = round(stat["drop"] + before - after, 4)
            stat["pass"] += int(after <= P.PC_OK < before)
            stat["sources"][source] = stat["sources"].get(source, 0) + 1

    def _poll_ai(self):
        if self.clock() - self._last_ai < 30:
            return
        self._last_ai = self.clock()
        path = self.ai_dir / "directives.jsonl"
        if not path.exists():
            return
        lines = path.read_text(encoding="utf-8").splitlines()
        for number in range(self.ai["dir_offset"], len(lines)):
            line = lines[number].strip()
            self.ai["dir_offset"] = number + 1
            if not line:
                continue
            try:
                directive = json.loads(line)
                error = P.validate_directive(directive) or self._apply_directive(directive)
            except ValueError as exc:
                directive, error = {"raw": line[:200]}, f"JSON 解析失败：{exc}"
            except Exception as exc:  # noqa: BLE001  单条指令失败不影响主循环
                error = f"{type(exc).__name__}: {exc}"
            append_jsonl(self.ai_dir / "applied.jsonl", {"ts": iso(self.clock()), "line": number + 1,
                                                        "directive": directive, "ok": not error,
                                                        "error": error})
            self._event("directive", line=number + 1, op=directive.get("op"), ok=not error,
                        **({"error": error} if error else {}))
        self.dirty = True

    def _apply_directive(self, d):
        op, ai = d["op"], self.ai
        why = d.get("reason") or d.get("note") or d.get("why") or ""
        if op == "exclude_field":
            ai["exclude_fields"][d["field"]] = why
            for jid in list(self.state["pending"]):
                if d["field"] in self.jobs[jid]["case"]["fields"]:
                    self.state["pending"].remove(jid)
                    self._record(self.jobs[jid], "SKIPPED", detail=f"AI 排除字段：{why}")
            for family in list(self._active()):      # 在途作业照收，家族不再推进
                if family["field"] == d["field"]:
                    self._close(family, {"verdict": "AI_EXCLUDED", "reason": f"AI 排除：{why}"})
        elif op == "skip_dataset":
            ai["skip_datasets"][d["dataset"]] = why
        elif op == "prioritize_dataset":
            opened = set(ai["opened_idx"]) | set(ai["priority"])
            idx = [i for i, f in enumerate(self.plan["fields"])
                   if f["dataset"] == d["dataset"] and i >= self.state["cursor"] and i not in opened]
            if not idx:
                return f"计划里没有 {d['dataset']} 的未开字段"
            ai["priority"].extend(idx)
        elif op == "inject":
            return self._inject(d)
        elif op == "add_fields":
            return self._add_fields(d)
        elif op == "disable_lever":
            ai["disabled"] = sorted(set(ai["disabled"]) | {d["lever"]})
            ai["enabled"] = [x for x in ai["enabled"] if x != d["lever"]]
            self._sync_disabled()
        elif op == "enable_lever":
            ai["enabled"] = sorted(set(ai["enabled"]) | {d["lever"]})
            ai["disabled"] = [x for x in ai["disabled"] if x != d["lever"]]
            self._sync_disabled()
        elif op == "lever_result":
            self._lever_result(d["lever"], d["pc_before"], d["pc_after"], d.get("source", "ai"),
                               d.get("dataset"))
            append_jsonl(self.run_dir / "pc_effects.jsonl", {"ts": iso(self.clock()), "source": d.get("source", "ai"),
                                                             **{k: d.get(k) for k in (
                "lever", "dataset", "field", "pc_before", "pc_after", "sharpe", "fitness", "alpha", "note")}})
        elif op == "arm_result":
            arm = d["arm"]
            if arm not in P.GROUP_ARMS and arm not in P.GATE_ARMS:
                return f"未知分支 {arm}"
            stat = self.state["arms"].setdefault(arm, [0, 0])
            stat[0] += int(d.get("n", 1))
            stat[1] += int(d["ok"]) if isinstance(d["ok"], bool) else int(d["ok"])
        elif op == "handoff_done":
            ai["handoff_done"][d["family"]] = {k: d.get(k) for k in ("verdict", "alpha", "note")}
        elif op == "pause":
            ai["paused"] = True
        elif op == "resume":
            ai["paused"] = False
        elif op == "slots":
            ai["slot_cap"] = min(d["value"], self.slots)
        return None

    def _add_fields(self, d):
        """计划外的字段追加进计划并插到最前面；已在计划里且还没开的，直接提前。只在付费额度有剩时开（13:00 后）。"""
        fields = self.plan["fields"]
        index = {(f["dataset"], f["field"]): i for i, f in enumerate(fields)}
        opened = set(self.ai["opened_idx"]) | set(self.ai["priority"])
        campaign=self.plan.get('campaign_id')
        done = ({(c.get("dataset"), c.get("field")) for c in self.state["closed"].values()
                 if not campaign or c.get('campaign_id')==campaign}
                | {(f["dataset"], f["field"]) for f in self._active()
                   if not campaign or f.get('campaign_id')==campaign or any(j in self.state.get('inflight',{}) for j in f.get('jobs',[]))})
        picked, appended = [], 0
        for row in d["fields"]:
            key = (row["dataset"], row["field"])
            if key in done:
                continue
            if key in index:
                i = index[key]
                if (self.plan.get('theme_required') and i in opened and i not in self.ai['priority']):
                    from theme_catalog import allows
                    if allows(self.root,self.settings,[row['field']],self.clock()):
                        self.ai['opened_idx']=[n for n in self.ai['opened_idx'] if n!=i]
                        opened.discard(i)
                if i in opened or i < self.state["cursor"]:
                    if not (self.plan.get('theme_required') and i not in opened):continue
            else:
                fields.append({**{k: row[k] for k in ("dataset", "field", "type", "alphas", "users", "coverage",
                                                       "category", "created", "arc_partner_regions", "arc_intersection_status", "selection_policy") if row.get(k) is not None},
                               "type": row.get("type") or "MATRIX", "source": d.get("source") or "ai_add_fields"})
                i = index[key] = len(fields) - 1
                appended += 1
            if i not in picked:
                picked.append(i)
        if not picked:
            return "这些字段都已经开过或测过"
        if d.get("front", True):
            self.ai["priority"][0:0] = picked
        else:
            self.ai["priority"].extend(picked)
        if appended:
            save_json(self.run_dir / "plan.json", self.plan)
        self._event("add_fields", n=len(picked), appended=appended, source=d.get("source"),
                    datasets=len({fields[i]["dataset"] for i in picked}))
        return None

    def _inject(self, d):
        """AI 设计的实验直接以 FULL 进入确认阶段，之后走同一条 PC → 调整 → 终审流水线。"""
        if 'case_settings' in d:
            error = P.validate_directive(d) or P.validate_case_settings(d, getattr(self, 'settings', {}))
            if error:
                return error
        roles = d.get("case_roles")
        if roles is not None and (not isinstance(roles, list) or len(roles) != len(d["exprs"])
                                  or any(r not in ("control", "variant") for r in roles)):
            return "case_roles 必须与 exprs 对齐并明确 control / variant"
        if d.get("baseline_expr") is not None and not isinstance(d["baseline_expr"], str):
            return "baseline_expr 必须是完整表达式"
        blocked = wave.load_blacklist() | set(self.ai["exclude_fields"])
        extra = list(d.get("extra_fields") or [])
        if blocked & ({d["field"]} | set(extra)):
            return "注入的字段在黑名单/排除名单里"
        for expr in d["exprs"]:
            try:
                tokenize(expr)
            except UnparseableExpression as error:
                return f"表达式无法切分：{error}"
            if not re.search(rf"\b{re.escape(d['field'])}\b", expr):
                return f"表达式里没有主字段 {d['field']}"
        known = next((f for f in self._dataset_fields(d["dataset"]) if f["field"] == d["field"]), {})
        settings = {**getattr(self, 'settings', {}), **(d.get("settings") or {}), "simulationMode": "FULL"}
        overrides = d.get('case_settings', [{} for _ in d['exprs']])
        cases = [{"expr": e, "settings": {**settings, **overrides[i], 'simulationMode': 'FULL'}, "mechanism": f"ai_inject_{i}", "stage": "CONFIRM",
                  "control": (roles[i] == "control" if roles is not None else i == 0),
                  "extra_fields": extra, "research_experiment": bool(d.get("research_experiment"))} for i, e in enumerate(d["exprs"])]
        family = self._open_family({"dataset": d["dataset"], "field": d["field"],
                                    "type": d.get("type") or known.get("type", "MATRIX"),
                                    "alphas": known.get("alphas"), "source": "ai_inject"},
                                   stage="CONFIRM", cases=cases, note=d.get("note"))
        family.update(research_experiment=bool(d.get("research_experiment")), seed_core=d.get("baseline_expr") or d["exprs"][0], seed_sign=1, seed_map={}, injected=True,
                      strong_seed=bool(d.get("strong")))
        if d.get("research_control"):
            family["research_control"] = d["research_control"]
        self._event("inject", family=family["id"], field=d["field"], n=len(cases))
        return None

    def _close(self, family, decision):
        from signal_strength import handoff_decision
        decision=handoff_decision(family.get("base") or {},decision)
        family.update(status="DONE", verdict=decision["verdict"], reason=decision["reason"],
                      closed=iso(self.clock()))
        append_jsonl(self.run_dir / "families.jsonl", family)
        # 🔴 2026-11-28：原来只存 field/dataset/verdict/reason 四个字段，
        # 导致「这个族当初是不是用错了终审 alpha」事后完全查不出来（补扫脚本扫出 0 条，
        # 不是没有可疑族，是数据没留）。现在补三个必要字段：
        #   base_alpha / base_pc  —— 杠杆选中的那条（和它降下来的 PC）
        #   final_alphas          —— 终审实际用的 alpha 列表
        # 只存 alpha id 和数字，不存 expr，state 体积增加可控。
        base_row = family.get("base") or {}
        self.state["closed"][family["id"]] = {
            "campaign_id": family.get('campaign_id'),
            "field": family.get("field"), "dataset": family.get("dataset"),
            "verdict": family.get("verdict"), "reason": family.get("reason"),
            "base_alpha": base_row.get("alpha"), "base_pc": family.get("pc_value"),
            "base_sibling": base_row.get("sibling"),
            "final_alphas": list((family.get("final_rows") or {}).keys()),
        }
        self.state["families"].pop(family["id"], None)
        posted = sum(1 for j in family["jobs"]
                     if self.results.get(j, {}).get("status") in ("OK", "UNVERIFIED", "PERMANENT"))
        best = family.get("base") or {}
        verdict = {"READY": "PASS", "SUBMITTABLE": "PASS", "NEAR": "NEAR", "INCOMPLETE": "AMBIGUOUS",
                   "PC_UNKNOWN": "AMBIGUOUS", "EXPERIMENT_COMPLETE":"AMBIGUOUS"}.get(decision["verdict"], "DEAD")
        # 🔴 2026-11-28 修（Codex 审查 #4）：这里原来把 region/channel 写死成 USA / REGULAR。
        # ASI Power Pool 跑出来的 123 条台账因此全被记成 USA + REGULAR，按地区/通道复盘时归错类。
        # 现在从本机实际 settings 和 profile 取。
        region = self.settings.get("region") or "USA"
        channel = "PP" if (self.profile or {}).get("kind") == "power_pool" else "REGULAR"
        append_jsonl(self.runs / "ledger.jsonl", {
            "tag": f"sm_{self.name}_{family['id']}", "date": self._today(),
            "research_id": f"sm_{self.name}", "region": region,
            "delay": self.settings.get("delay", 1),
            "universe": self.settings["universe"], "dataset": family["dataset"],
            "field": family["field"], "alphas": posted,
            "best": {"aid": best.get("alpha"), "sharpe": best.get("sharpe"),
                     "fitness": best.get("fitness"), "tvr": best.get("turnover"),
                     "margin": best.get("margin_bp"), "pc": family.get("pc_value")},
            "verdict": verdict, "reason_codes": [decision["verdict"]], "channel": channel,
            "next": decision["reason"], "evidence": f"30_runs/{self.wave_dir.name}"})
        if decision.get("blacklist"):
            with (self.run_dir / "blacklist_suggestions.txt").open("a", encoding="utf-8") as f:
                f.write(f"{decision['blacklist']}  # {self._today()} {family['dataset']} {decision['reason']}\n")
        self._auto_handoff(family, decision)
        if decision.get("handoff"):
            append_jsonl(self.run_dir / "handoff_seeds.jsonl", {
                "ts": iso(self.clock()), "family": family["id"], "dataset": family["dataset"],
                "field": family["field"], "base": best, "pc": family.get("pc_value"),
                "final": family.get("final"), "reason": decision["reason"],
                "settings": effective_settings(self.settings, best.get("settings"))})
        # 可交档（SUBMITTABLE）与全项通过（READY）一起进面板「可交」栏：前者只差 PC，提交那一刻才算
        if decision["verdict"] in ("READY", "SUBMITTABLE"):
            for alpha in (decision.get("ready") or decision.get("submittable") or []):
                row = (family.get("final_rows") or {}).get(alpha, {})
                append_jsonl(self.run_dir / "candidates.jsonl", {
                    "ts": iso(self.clock()), "alpha": alpha, "family": family["id"],
                    "dataset": family["dataset"], "field": family["field"], "expr": row.get("expr"),
                    "settings": effective_settings(self.settings, row.get("settings")),
                    "submittable": decision["verdict"] == "SUBMITTABLE",
                    "verdict": (family.get("final") or {}).get(alpha)})
        if decision["verdict"] in ("READY", "SUBMITTABLE", "NEAR"):
            self._render_candidates()
        self._event("close", family=family["id"], field=family["field"],
                    verdict=decision["verdict"], reason=decision["reason"])
        self.dirty = True

    def _family_handed_off(self, family):
        """这个族是不是已经交过 WorkBuddy 了（按 family id 判，不看 alpha）。
        已经跑完的（done/dropped）也算交过 —— 反复交只会重复劳动。"""
        try:
            import wb_queue  # noqa: PLC0415
            items = wb_queue.state(self.runs / "workbuddy_queue.jsonl")
        except Exception:  # noqa: BLE001
            return False
        fid = family.get("id")
        return any(it.get("family") == fid for it in items.values())

    def _tried_levers(self, family):
        """机器在这条族上已经试过哪些杠杆、各自 PC 效果如何（给 WorkBuddy 避免重复劳动）。"""
        out = []
        try:
            for row in read_jsonl(self.run_dir / "pc_effects.jsonl"):
                if row.get("field") != family.get("field"):
                    continue
                lever = row.get("lever") or row.get("mechanism")
                before, after = P.num(row.get("pc_before")), P.num(row.get("pc_after"))
                if not lever:
                    continue
                out.append({"lever": lever, "pc_before": before, "pc_after": after,
                            "delta": round(after - before, 4) if None not in (before, after) else None})
        except Exception:  # noqa: BLE001  读不到就不带，不影响交接
            pass
        return out[-8:]        # 只留最近 8 条，别把队列撑爆

    def _auto_handoff(self, family, decision):
        """调了很久没调成功的，自动写进 30_runs/workbuddy_queue.jsonl（tools/wb_queue.py 同一个文件）。"""
        verdict = decision["verdict"]
        if verdict not in AUTO_WB_VERDICTS:
            return None
        # 🔴 2026-11-28（Claude 审查）：队列按 alpha id 去重，同一族换个 alpha 就会再加一行
        # （面板上明写「同一家族只能交一条」）。改成按 family 去重：这个族已经交过就跳过。
        if self._family_handed_off(family):
            return None
        if self.profile.get("kind") != "regular":   # 用户 2026-11-25：WorkBuddy 只做 USA；ASI 的近失留在本计划的 handoff_seeds
            return None
        full = [self.results[j] for j in family["jobs"] if self.results.get(j, {}).get("status") == "OK"
                and (self.jobs.get(j, {}).get("settings") or {}).get("simulationMode") == "FULL"
                and P.num(self.results[j].get("fitness")) is not None]
        if len(full) < self.auto_wb_min_full:
            return None
        finals = family.get("final") or {}
        pool = [r for r in full if r.get("alpha") in finals] or full     # 优先终审读过的那几条

        # 🔴 2026-11-28（Claude 审查）：原来按 Fitness 最高挑，但**对 PC 被卡的族，
        # Fitness 最高的往往正是 PC 最差的**（Fitness 高只因 Sharpe 高，而高 Sharpe 的条
        # 更容易和已交的撞）。改成分层排序：
        #   ① 硬项 FAIL 少的优先（能救的空间大）
        #   ② PC 低的优先（PC 高说明这个族整体拥挤，挑最低的才有救）
        #   ③ 最后才看 Fitness
        def _pick_key(r):
            v = (finals.get(r.get("alpha")) or {})
            fails = len(v.get("fails") or [])
            pc = P.num(v.get("pc"))
            pc = pc if pc is not None else P.num((family.get("pc") or {}).get(r.get("alpha")))
            pc = pc if pc is not None else 1.0
            return (fails, pc, -(P.num(r.get("fitness")) or 0), -(P.num(r.get("sharpe")) or 0))

        top = min(pool, key=_pick_key)
        sh, fit = P.num(top.get("sharpe")), P.num(top.get("fitness"))
        if sh is None or (verdict != "NEAR" and (sh < AUTO_WB_SHARPE or fit < AUTO_WB_FITNESS)):
            return None
        best = {**top, "expr": (self.jobs.get(top["job"], {}).get("case") or {}).get("expr")}
        tvr = P.num(top.get("turnover"))
        pc = P.num((finals.get(top["alpha"]) or {}).get("pc"))
        pc = pc if pc is not None else P.num((family.get("pc") or {}).get(top["alpha"]))
        word = {"NEAR": "近失", "FINAL_FAIL": "终审未过", "EXHAUSTED": "调法用尽", "PC_UNKNOWN": "PC 未出"}[verdict]
        # 🔴 2026-11-28 修：decision["reason"] 本身已经带了「终审未过：」这类前缀（见
        # smart_policy._after_final:1649），这里再加一次就成了「终审未过：终审未过：DATA_DIVERSITY…」。
        # 现在：reason 若已以同一 word 开头就原样用，否则才补前缀。
        reason = str(decision.get("reason") or "")
        head = reason if reason.startswith(word) else f"{word}：{reason}"
        note = (f"{head}；主回测器已跑 {len(full)} 条 FULL，最好 Sharpe {sh:.2f} / Fitness {fit:.2f}"
                + (f" / 换手 {tvr * 100:.1f}%" if tvr is not None else "") + (f" / PC {pc:.3f}" if pc is not None else ""))
        row = {"ts": iso(self.clock()), "op": "add", "alpha": best["alpha"], "note": note, "by": "machine",
               "family": family["id"], "dataset": family["dataset"], "field": family["field"],
               "verdict": verdict, "full_runs": len(full), "expr": best.get("expr"), "plan": self.name,
               # 🔴 2026-11-28：交接时把「卡点 / 目标 / 已试过什么」写结构化，WorkBuddy 不用再读自由文本。
               # 依据 Claude 审查：原来只有 note 一段话，WorkBuddy 无法一眼看出该动哪个杠杆，
               # 也看不到机器已经试过哪些（pc_effects.jsonl 里有的效果）⇒ 会重复劳动。
               "blockers": sorted(set((finals.get(top["alpha"]) or {}).get("fails") or [])
                                  | set((finals.get(top["alpha"]) or {}).get("pending") or [])),
               "goal": ("相关性 ≤0.70 且硬项零 FAIL" if verdict == "NEAR"
                        else "硬项零 FAIL 且 Sharpe/Fitness 达标"),
               "tried": self._tried_levers(family),
               "before": {"sh": sh, "fit": fit, "tvr": tvr, "pc": pc,
                          "fails": sorted((finals.get(top["alpha"]) or {}).get("fails") or [])}}
        # 🔴 2026-11-28 修（Claude 审查）：原来直接 append_jsonl 写队列，绕过了 wb_queue.append 的
        # alpha 校验和文件锁 —— 队列里曾出现过 "A2x0" 这种 4 位的测试 id，就是这么写进去的。
        # 现在走同一个入口（带锁 + 校验），失败才退回裸写，不让交接因为一个坏 id 整个崩掉。
        try:
            import wb_queue  # noqa: PLC0415
            # 🔴 2026-11-28 修：wb_queue.append 默认写模块级 QUEUE（真实 30_runs/），
            # 而回测器的数据根是 self.runs（测试里是 tmp_path/30_runs）。
            # 不传 path 的话，测试会直接污染生产队列 —— 实测一次跑测试就往真实队列写了 6 行
            # A2x00000 这种假 id。这里显式传 self.runs 下的队列文件。
            wb_queue.append({k: v for k, v in row.items() if k != "ts"},
                            path=self.runs / "workbuddy_queue.jsonl")
        except ValueError as error:
            # 🔴 2026-11-28（Claude 审查）：ValueError 是【校验失败】（不像 alpha id / 状态不合法），
            # 兜底裸写等于把坏 id 又塞回队列（11-23 的 "A2x0" 就是这么进去的）。
            # 校验失败一律丢弃，只记事件；只有锁/IO 这类真故障才退回裸写。
            self._event("wb_handoff_rejected", family=family["id"], alpha=best.get("alpha"),
                        detail=str(error)[:120])
            return None
        except Exception as error:  # noqa: BLE001
            self._event("wb_handoff_fallback", family=family["id"], detail=str(error)[:120])
            append_jsonl(self.runs / "workbuddy_queue.jsonl", row)
        self._event("wb_handoff", family=family["id"], alpha=best["alpha"], verdict=verdict, full=len(full))
        return row

    def _render_candidates(self):
        ready = read_jsonl(self.run_dir / "candidates.jsonl")
        near = read_jsonl(self.run_dir / "handoff_seeds.jsonl")
        full = [c for c in ready if not c.get("submittable")]
        later = [c for c in ready if c.get("submittable")]
        lines = [f"# Smart Machine 候选 · {self.name}", "", f"更新于 {iso(self.clock())}。"
                 "只做回测与核验，**是否提交由用户决定**。", ""]
        if later:      # 醒目提示：这一档以前全被丢进 WB 队列，用户根本看不到
            lines += [f"> 🔔 **有 {len(later)} 条历史待核验候选（PC 未通过）** —— 硬项全过、逐年没死、本地 SC 达标，"
                      "PC 结果未完成，不能按可提交候选处理。", ""]
        lines += ["## 全项通过（PC/SC/硬项/尾段）", "", "> 同一家族是同一条腿，只能交一条；交完其余 SC 会重算。", ""]
        lines += ["| alpha | 家族 | 数据集 | 字段 | PC | SC | 表达式 |", "|---|---|---|---|---:|---:|---|"]
        for c in full:
            v = c.get("verdict") or {}
            lines.append(f"| `{c['alpha']}` | {c['family']} | {c['dataset']} | {c['field']} | {v.get('pc')} | "
                         f"{v.get('sc')} | `{c.get('expr')}` |")
        if later:
            lines += ["", "## 历史待核验候选（不可按已通过处理）", "",
                      "> 硬项全过 + 逐年无死年份 + 本地 SC 达标。PC 尚未核验，"
                      "这一栏不属于可提交清单。同族只能交一条，交完其余 SC 会重算。", "",
                      "| alpha | 家族 | 数据集 | 字段 | 本地 SC | 待出项 | 表达式 |",
                      "|---|---|---|---|---:|---|---|"]
            for c in later:
                v = c.get("verdict") or {}
                lines.append(f"| `{c['alpha']}` | {c['family']} | {c['dataset']} | {c['field']} | "
                             f"{v.get('sc')} | {'、'.join(v.get('pending') or []) or '—'} | `{c.get('expr')}` |")
        lines += ["", "## 近失种子（交 WorkBuddy 定向调优）", "",
                  "| 字段 | 最好 | PC | 卡点 |", "|---|---|---:|---|"]
        for n in near[-50:]:
            lines.append(f"| {n['field']} | {P.fmt(n.get('base'))} | {n.get('pc')} | {n['reason']} |")
        (self.run_dir / "candidates.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # ---------------------------------------------------------------- 投递
    def _next_pending(self, paid_ok):
        best = None
        for index, jid in enumerate(self.state["pending"]):
            job = self.jobs[jid]
            if not self._theme_job_allowed(job):
                continue
            if not paid_ok and not job["free"]:
                continue
            rank = (P.STAGE_PRIORITY.get(job["stage"], 9), int(job['free']) if paid_ok else 0, index)
            if best is None or rank < best[0]:
                best = (rank, jid)
        if best:
            self.state["pending"].remove(best[1])
            return best[1]
        return None

    def _capacity(self):
        cap = min(self.slots, self.ai.get("slot_cap") or self.slots)
        # 🔴 2026-11-28（用户审查）：额度休眠必须跨重启有效。
        # ratelimit 读数只有 10 分钟新鲜期，重启后往往是「过期值」⇒ 会按满并发投递、再撞 429。
        # quota_sleep_until 存在 state.json 里，先看它：没到点就直接 0 槽。
        sleep_until = self.state.get("quota_sleep_until")
        if sleep_until:
            if sleep_until > self.clock():
                if not getattr(self, "free_set", None):
                    return 0
            else:
                self.state.pop("quota_sleep_until", None)
                self.state.pop("quota_sleep_logged", None)
        # 🔴 2026-11-28（P2 配额空转）：429 退避窗口内直接 0 槽，一次请求都不发。
        throttle_until = self.state.get("throttle_until")
        if throttle_until:
            if throttle_until > self.clock():
                return 0
            self.state.pop("throttle_until", None)
        if self.state.get("quota_sleep_until", 0) > self.clock():
            return min(cap, 1) if getattr(self, "free_set", None) else 0
        ceiling = self.state["ceiling"]
        # ⚠️ 这里必须用 `is not None` 而不是 `if ceiling.get("value")`：
        # 429 退避时 ceiling 会设成 0（slots_used=0 时），而 0 是 falsy，
        # 写成 `if ceiling.get("value")` 会把「上限 0」当成「没设上限」直接跳过。
        if ceiling.get("value") is not None and ceiling.get("until", 0) > self.clock():
            return min(cap, ceiling["value"])
        # 2026-11-27 修：按平台真实剩余额度主动降并发。
        # 昨晚 19:43 额度刷到 5000，19:45 只剩 452 —— 53 秒烧掉 4548 条，
        # 之后从 20:00 到次日 09:00 全是 429（每小时 700~790 次），整夜 12 小时只推进 625 个字段。
        # 平台是按「请求次数」限流，不是按「模拟条数」：6 槽 × 10 条/批 = 每批 1 次请求，
        # 但 children 对账、检查轮询也各算一次。剩余额度低时把并发压到 1~2，能跑但不会再撞墙。
        rl = self.state.get("ratelimit") or {}
        remaining = rl.get("remaining")
        # 读数只在 10 分钟内算数：再老就是过时值，用它会误判（比如半夜剩下的 0 一直卡到早上）
        fresh = rl.get("at") and (self.clock() - rl["at"]) < 600
        if remaining is not None and fresh:
            if remaining <= 0:
                # 🔴 2026-11-28 修（Claude 审查）：原来 remaining<=0 仍返回 1 个槽「探路」。
                # 但 X-Ratelimit-Reset 明明已经存下来了（就是恢复倒计时），却从没被用过 ——
                # 于是额度干了的十几个小时里，每个循环都白投 1 条、每次都被 429 打回，
                # 11-26 那晚 9754 次无效请求就是这么来的。
                # 现在：reset 还没到就直接返回 0（不投），并把恢复时刻写进 state 供面板显示。
                reset_at = (rl.get("at") or 0) + (rl.get("reset") or 0)
                if reset_at > self.clock():
                    self.state["quota_sleep_until"] = reset_at
                    if not self.state.get("quota_sleep_logged"):
                        self.state["quota_sleep_logged"] = True
                        self._event("quota_sleep", remaining=int(remaining),
                                    until=iso(reset_at), secs=int(reset_at - self.clock()))
                        self.dirty = True
                    return min(cap, 1) if getattr(self, "free_set", None) else 0
                return min(cap, 1)            # reset 已过（读数可能是旧的）：留 1 槽探路
            if remaining < 300:
                return min(cap, 1)
            if remaining < 1000:
                return min(cap, 2)
        return cap

    def _quota_left(self):
        """每日上限只算占配额的模拟（用户 2026-11-24：主回测器 4800 条，WorkBuddy 200 条）。
        平台 2026-11-25 起：只用 Alphas = 0 字段（+PV1 支撑字段）的模拟不计入 5000，所以这里也不计。"""
        if self.plan.get("free_only"):
            return 0
        if self.state.get("quota_sleep_until", 0) > self.clock():
            return 0
        rl = self.state.get("ratelimit") or {}
        if (rl.get("remaining") is not None and rl["remaining"] <= 0
                and (rl.get("at") or 0) + (rl.get("reset") or 0) > self.clock()):
            return 0
        return self.daily_cap - self._count("paid")

    def _throttle(self, now, *, inflight=None, n=None):
        """429 后登记指数退避，并返回本次退避秒数。

        为什么要退避而不是「等 300 秒再试」：
            两个 worker 并行时（sm_usa_d1_sweet + sm_asi_pp）会互相抢并发槽，
            各自把 ceiling 设成 max(1, slots_used) ⇒ 至少留 1 槽 ⇒ 双方各投 1 条 ⇒
            再双双 429。实测两晚 19953 次 throttled 就是这么来的。
            退避 + 允许 ceiling=0 才能让两边都真正让出。

        退避序列 10/20/40/80/160/300 秒封顶，投成功一条后由 _throttle_clear() 清零。
        """
        streak = int(self.state.get("throttle_streak") or 0) + 1
        self.state["throttle_streak"] = streak
        base = min(THROTTLE_BACKOFF_MAX, THROTTLE_BACKOFF_BASE * (2 ** min(streak - 1, 5)))
        # 抖动（2026-11-28 用户提示）：两个 worker 同时撞 429 时，若都按同一条
        # 10/20/40/80 曲线退避，就会「一起退、一起回来、再一起撞」——
        # 退避本身变成了同步器。±25% 抖动把重试点错开。
        backoff = min(THROTTLE_BACKOFF_MAX, max(1.0, base * random.uniform(0.75, 1.25)))
        self.state["throttle_until"] = now + backoff
        # ceiling 不再用 max(1, ...)：slots_used=0 还硬留 1 槽，就是空转的源头。
        self.state["ceiling"] = {"value": self._slots_used(), "until": now + backoff}
        payload = {"inflight": self._slots_used() if inflight is None else inflight,
                   "streak": streak, "backoff": backoff}
        if n:
            payload["batch"] = n
        self._event("throttled", **payload)
        self.dirty = True
        return backoff

    def _throttle_clear(self):
        """真的投出去一条之后清掉退避，别让历史 streak 一直压着并发。"""
        if self.state.pop("throttle_streak", None) is not None:
            self.state.pop("throttle_until", None)
            self.dirty = True

    def _quota_exhausted_by_platform(self, response):
        """平台明确说「今天没了」⇒ 直接把本地额度清零，别再投。

        2026-11-27 血的教训：DAILY_SIMULATION_LIMIT_EXCEEDED 和 CONCURRENT_SIMULATION_LIMIT_EXCEEDED
        是两回事，而原来的代码把两者都当成「等 300 秒再试」：
          · CONCURRENT = 并发槽位满，等一会儿确实会好
          · DAILY      = 今天的 5000 次已经用完，等到明天 13:00 才会好
        昨晚 19:43 配额刚刷新到 5000，19:45 只剩 452（53 秒烧掉 4548 次），20:00 起撞日限；
        程序却以为只是并发问题，继续每秒重试 —— 9754 次全是无效消耗，空转 12 小时。
        现在：读到 DAILY_* 就把当日 paid 计数拉满，_quota_left() 归零，主循环自然转成免费模式/待命。
        """
        text = (getattr(response, "text", "") or "").lower()
        if "daily_simulation_limit" in text:
            today = self._quota_day()
            self.state["counters"]["paid"][today] = self.daily_cap
            self.state["quota_blocked_at"] = self.clock()
            self._event("daily_quota_exhausted", cap=self.daily_cap)
            self.dirty = True
            return True
        return False

    # ---------------------------------------------------------------- 免费字段（Alphas = 0）
    def _load_free_list(self):
        st = self.settings
        name = f"free_fields_{str(st.get('region', 'USA')).lower()}_{str(st.get('universe', 'TOP3000')).lower()}_d{st.get('delay', 1)}.json"
        path = self.root / "foundation" / name
        info = read_json(path, {}) or {}
        until = info.get("valid_through")
        if info and until and time.strftime("%Y-%m-%d", time.localtime(self.clock())) > until:
            self._event("free_list_expired", path=str(path), valid_through=until)
            info = {}
        self.free_info = info
        self.free_set = set(info.get("zero_fields") or [])
        self.free_queue = list(info.get("fields") or [])
        self._free_by_ds = defaultdict(list)
        for f in self.free_queue:
            self._free_by_ds[f["dataset"]].append(f)
        for job in self.jobs.values():           # 旧作业的 free 标记按今天平台清单重算（只影响计数）
            job["free"] = self._is_free_expr(job["case"]["expr"], job.get('settings'))

    def _is_free_expr(self, expr, settings=None):
        # A field's zero-cost status is scoped to the loaded universe snapshot.
        actual = settings if settings is not None else self.settings
        if any(actual.get(k) != self.settings.get(k) for k in ('region', 'universe', 'delay')):
            return False
        return P.uses_only(expr, self.free_set)

    def _free_only(self, family):
        """额度用完时，Alphas = 0 字段的家族只生成免费作业（不加 cap 分桶、close/volume 门控、付费字段的腿）。"""
        return self._quota_left() <= 0 and family["field"] in self.free_set

    def _expr_ok(self, family, expr):
        if not P.pp_ok(expr):
            return False
        return not self._free_only(family) or self._is_free_expr(expr)

    def _refill_free(self):
        if self.plan.get("injection_only"):
            return
        if len(self.free_queue) - self.state.get("free_cursor", 0) >= 50:
            return
        if self.clock() < getattr(self, "_free_supply_error_until", 0):
            return
        try:
            from free_pool_supply import FreeSupply
            if not hasattr(self, "_free_supply"):
                self._free_supply = FreeSupply(self.root, self.client, self.clock)
            result = self._free_supply.tick(self.state, self.settings)
        except Exception as error:
            self._free_supply_error_until = self.clock() + 300
            self.state["free_supply"] = dict(status="SUPPLY_ERROR", error_type=type(error).__name__, at=self.clock(), next_at=self._free_supply_error_until)
            self.dirty = True
            return
        if result.get("status") not in ("BACKOFF", "BUSY"):
            self.state["free_supply"] = dict(result, at=self.clock())
            self.dirty = True
        if result.get("added"):
            self._load_free_list()
            self._event("free_supply", **result)

    def _open_free(self):
        names = ({f["field"] for f in self._active()} | {c.get("field") for c in self.state["closed"].values()}
                 | set(self.state["free_opened"]))
        breadth = bool(self.plan.get('breadth_mode'))
        indices = list(range(self.state['free_cursor'], len(self.free_queue)))
        if breadth:
            counts = defaultdict(int)
            for f in self.state.get('families', {}).values():
                if f.get('campaign_id') == self.plan.get('campaign_id'):
                    counts[f['dataset']] += 1
            indices.sort(key=lambda i: (counts[self.free_queue[i]['dataset']], i))
        for index in indices:
            field = self.free_queue[index]
            # Do not move the cursor past unconsumed fields when selecting a later
            # dataset. free_opened persists the out-of-order selection on restart.
            if not breadth or index == self.state['free_cursor']:
                self.state['free_cursor'] = index + 1
            self.dirty = True
            if field["field"] in names or field["field"] not in self.free_set:
                continue
            reason = self._skip_reason(field, free=True)
            if reason:
                key = f"FREE_{reason}"
                self.state["skipped"][key] = self.state["skipped"].get(key, 0) + 1
                continue
            self.state["free_opened"].append(field["field"])
            fam = self._open_family({**field, "alphas": 0, "source": "free_pool"})
            # 必须显式打标：额度还有剩时开免费字段，_free_only() 会返回 False，
            # 光靠它判不出「这条是免费池来的」，配对就会漏进来（用户 2026-11-26 要求免费池不搞配对）。
            if fam:
                fam["free_pool"] = True
            return True
        return False

    def _blocked(self, family, pending):
        """额度用完时只剩付费作业在排队的家族：不占「同时推进」的名额，免得挡住免费字段。"""
        own=[j for j in family.get('stage_jobs',[]) if j in pending]
        if own and not any(self._theme_job_allowed(self.jobs[j]) for j in own):
            return True
        if self._quota_left() > 0:
            return False
        mine = [j for j in family.get("stage_jobs", []) if j in pending]
        return bool(mine) and not any(self.jobs[j]["free"] for j in mine) and not any(
            j in self.state["inflight"] for j in family.get("stage_jobs", []))

    def _postable(self):
        if self._quota_left() > 0:
            return sum(self._theme_job_allowed(self.jobs[j]) for j in self.state['pending'])
        return sum(1 for j in self.state["pending"] if self.jobs[j]["free"] and self._theme_job_allowed(self.jobs[j]))

    def _theme_job_allowed(self,job):
        if self.plan.get('campaign_datasets') and (job.get('case') or {}).get('dataset') not in self.plan['campaign_datasets']:return False
        if (job.get('case') or {}).get('dataset') in (getattr(self,'ai',{}).get('skip_datasets') or {}):return False
        if self.plan.get('campaign_id') and not self.plan.get('injection_only'):
            family=(self.state.get('families') or {}).get(job.get('family'),{})
            if family.get('campaign_id')!=self.plan['campaign_id']:return False
        if not self.plan.get('theme_required'):return True
        from theme_catalog import allows
        return allows(self.root,job.get('settings') or self.settings,(job.get('case') or {}).get('fields') or [],self.clock())

    def _slots_used(self):
        """平台按「次」算槽：一个批量模拟占 1 槽；批量拆开后的子模拟、读详情阶段都不再占槽。"""
        live = sum(1 for b in self.state["batches"].values() if b["phase"] in ("sending", "poll"))
        return live + sum(1 for rec in self.state["inflight"].values()
                          if not rec.get("batch") and not rec.get("child") and rec["phase"] in ("sending", "poll"))

    def _fill(self):
        posted = False
        if self.ai.get("paused"):          # 暂停只停新投递，在途照收
            return posted
        while self._slots_used() < self._capacity() and self.state["pending"]:
            group = self._take_group(self.batch, max(0, self._quota_left()))
            if not group:
                break
            self._beat()
            outcome = self._post(group[0]) if len(group) == 1 else self._post_batch(group)
            if outcome == "throttled":
                # 🔴 2026-11-28 修（P2 配额空转）：被限流打回**不算有进展**。
                # 原来这里先 posted = True 再 break，主循环看到 moved=True 就只 sleep(1)，
                # 变成「投一次 → 429 → 睡 1 秒 → 再投」的死循环：
                # 11-26~11-27 两晚 sm_usa_d1_sweet 10114 次、sm_asi_pp 9829 次无效请求。
                # 现在返回 False，主循环走 POLL_SECONDS；真正的等待由 _capacity() 里的
                # throttle_until 指数退避负责。
                break
            posted = True
        return posted

    def _compat_key(self, job):
        st = job["settings"] or {}
        return tuple(sorted((k, json.dumps(v, sort_keys=True)) for k, v in st.items()))

    def _take_group(self, size, paid_left):
        """按优先级取第一条，再从待投里挑设置兼容的凑满一批（不兼容的留在原位，下一批再投）。
        付费作业最多 paid_left 条；免费作业（只用 Alphas = 0 字段）不受额度限制。"""
        group, key, blocked, paid = [], None, set(wave.load_blacklist()), 0
        while len(group) < size and self.state["pending"]:
            if not group:
                jid = self._next_pending(paid_ok=paid_left > 0)
                if jid is None:
                    break
            else:
                ranked = sorted(((P.STAGE_PRIORITY.get(self.jobs[j]["stage"], 9), int(self.jobs[j]['free']), i, j)
                                 for i, j in enumerate(self.state["pending"])
                                 if j not in self.state["solo"] and self._compat_key(self.jobs[j]) == key
                                 and self._theme_job_allowed(self.jobs[j])
                                 and (self.jobs[j]["free"] or paid < paid_left)))
                if not ranked:
                    break
                jid = ranked[0][3]
                self.state["pending"].remove(jid)
            job = self.jobs[jid]
            if self.results.get(jid, {}).get("status") in P.TERMINAL:
                continue
            if blocked & set(job["case"]["fields"]):
                self._record(job, "BLACKLISTED", detail="字段黑名单（投递前复核）")
                continue
            if jid in self.state["solo"]:      # 批量被 400 拒过：单独投，找出是哪一条有问题
                if group:
                    self.state["pending"].insert(0, jid)
                    break
                self.state["solo"].remove(jid)
                return [job]
            if not group:
                key = self._compat_key(job)
            group.append(job)
            paid += 0 if job["free"] else 1
        return group

    def _post_batch(self, jobs):
        now = self.clock()
        self.state["seq"]["batch"] = self.state["seq"].get("batch", 0) + 1
        bid = f"b{self.state['seq']['batch']:06d}"
        ids = [j["job"] for j in jobs]
        batch = {"jobs": ids, "phase": "sending", "sent_at": now, "next_at": now + 120, "misses": 0, "errors": 0}
        self.state["batches"][bid] = batch
        for jid in ids:
            self.state["inflight"][jid] = {"phase": "batch", "batch": bid, "sent_at": now, "next_at": now + 120,
                                           "misses": 0, "errors": 0}
        self._save_state(force=True)                      # 先落盘再投递：中断后能对账
        body = [{"type": "REGULAR", "settings": j["settings"], "regular": j["case"]["expr"]} for j in jobs]
        try:
            response = self._post_once(body)
        except Exception as error:  # noqa: BLE001  网络中断：平台是否收到未知 ⇒ 稍后逐条对账
            batch["detail"] = type(error).__name__
            self._event("post_uncertain", batch=bid, n=len(ids), detail=batch["detail"])
            return "uncertain"
        code = response.status_code
        self._ratelimit(response)
        url = simulation_url(response.headers.get("Location"))
        if code in (200, 201, 202) and url:
            batch.update(phase="poll", url=url, next_at=now + SIM_FIRST_POLL)
            today = self._quota_day()
            for job in jobs:
                for kind in ("posted",) + (() if job["free"] else ("paid",)):
                    self.state["counters"][kind][today] = self.state["counters"][kind].get(today, 0) + 1
            self._throttle_clear()          # 投出去了：清掉 429 退避，别让历史 streak 压着并发
            self.dirty = True
            return "ok"
        if code in (429, 401, 403):
            self._drop_batch(bid)
            self.state["pending"][0:0] = ids
            if code == 429:
                # 先分辨是「今天没了」还是「并发满」：日配额用完就不再重试，等 13:00 刷新。
                if self._quota_exhausted_by_platform(response):
                    return "exhausted"
                self._throttle(now, inflight=self._slots_used(), n=len(ids))
            elif code == 401:
                self.client.login()
            return "throttled"
        if code in (400, 422):
            self._drop_batch(bid)
            self.state["pending"][0:0] = ids
            text = response.text or ""
            found = re.search(r"multiple values for (\w+)", text)
            if found:                                    # 设置不兼容：记下这个字段，以后分开成批，不拆成单条
                name = re.sub(r"_(\w)", lambda m: m.group(1).upper(), found.group(1))
                strict = self.state.setdefault("batch_strict", [])
                if name not in strict:
                    strict.append(name)
                self._event("batch_incompatible", n=len(ids), setting=name)
                return "ok"
            self.state["solo"].extend(i for i in ids if i not in self.state["solo"])  # 不知道是哪一条：拆开单独投
            self._event("batch_rejected", n=len(ids), detail=(response.text or "")[:200])
            return "ok"
        batch["detail"] = f"HTTP {code}"                 # 状态未知，留待对账
        return "uncertain"

    def _post_once(self, body):
        """模拟 POST 只发一次：底层 _request 遇到超时会自动重发（最多 5 次），平台若已收到就会重复投递。
        响应不明（超时/断线）直接抛给调用方，走「sending → 按历史对账」的老流程。GET 仍然自动重试。"""
        session = getattr(self.client, "s", None)
        if session is not None and hasattr(session, "request"):
            return session.request("POST", f"{API}/simulations", json=body, timeout=30)
        return self.client._request("POST", f"{API}/simulations", json=body)

    def _drop_batch(self, bid):
        batch = self.state["batches"].pop(bid, None) or {}
        for jid in batch.get("jobs", []):
            rec = self.state["inflight"].get(jid)
            if rec and rec.get("batch") == bid:
                self.state["inflight"].pop(jid, None)
        self.dirty = True

    def _post(self, job):
        now = self.clock()
        rec = {"phase": "sending", "sent_at": now, "next_at": now + 120, "misses": 0, "errors": 0}
        self.state["inflight"][job["job"]] = rec
        self._save_state(force=True)                      # 先落盘再投递：中断后能对账
        body = {"type": "REGULAR", "settings": job["settings"], "regular": job["case"]["expr"]}
        try:
            response = self._post_once(body)
        except Exception as error:  # noqa: BLE001  网络中断：平台是否收到未知 ⇒ 稍后对账
            rec["detail"] = type(error).__name__
            self._event("post_uncertain", job=job["job"], detail=rec["detail"])
            return "uncertain"
        code = response.status_code
        self._ratelimit(response)
        url = simulation_url(response.headers.get("Location"))
        if code in (200, 201, 202) and url:
            rec.update(phase="poll", url=url, next_at=now + SIM_FIRST_POLL)
            today = self._quota_day()
            for kind in ("posted",) + (() if job["free"] else ("paid",)):
                self.state["counters"][kind][today] = self.state["counters"][kind].get(today, 0) + 1
            self._throttle_clear()          # 投出去了：清掉 429 退避
            self.dirty = True
            return "ok"
        self.state["inflight"].pop(job["job"], None)
        if code == 429:
            self.state["pending"].insert(0, job["job"])
            if self._quota_exhausted_by_platform(response):
                return "exhausted"
            self._throttle(now)
            return "throttled"
        if code in (401, 403):
            self.state["pending"].insert(0, job["job"])
            if code == 401:
                self.client.login()
            return "throttled"
        if code in (400, 422):
            self._record(job, "PERMANENT", detail=(response.text or "")[:300])
            return "ok"
        self.state["inflight"][job["job"]] = rec          # 状态未知，留待对账
        rec["detail"] = f"HTTP {code}"
        return "uncertain"

    # ---------------------------------------------------------------- 回执
    def _beat(self, force=False):
        """刷新主脚本锁的心跳。长循环里每 20 秒调一次：smart_watchdog 以心跳超过 10 分钟判卡死并重启，
        网络慢时单次请求可达 ~3 分钟，只在 step() 开头刷新会被误判。"""
        now = time.monotonic()
        if not force and now - self._last_beat < 20:
            return
        self._last_beat = now
        for lock in self.locks:
            lock.heartbeat()

    def _poll_batches(self):
        now = self.clock()
        for bid, batch in list(self.state["batches"].items()):
            self._beat()
            if batch.get("next_at", 0) > now:
                continue
            if batch["phase"] == "sending":       # 投递状态未知（中断/非常规 HTTP）：逐条按历史对账
                self._dissolve(bid, final=False)
            else:
                self._poll_batch(bid, batch)

    def _cancel_batch(self, bid, batch, age):
        """课程纪律：超过 30 分钟没结果就对 location 发 DELETE，主动释放槽位。

        理由不是省服务器，而是省自己：慢表达式跑到一两个小时，最后返回的仍是超时，
        那一两个小时的槽位等于什么都没产出。DELETE 后照旧按历史对账，平台若其实已完成仍能拿回结果。
        """
        url = batch.get("url")
        batch["cancelled"] = self.clock()
        code = None
        if url:
            try:
                code = self.client._request("DELETE", url).status_code
            except Exception as error:  # noqa: BLE001  取消失败不影响对账
                code = type(error).__name__
        batch["cancel_code"] = code
        batch["next_at"] = self.clock() + 20          # 给平台收尾，再走对账
        self.dirty = True
        self._event("sim_cancelled", batch=bid, n=len(batch.get("jobs") or []),
                    age=int(age), code=code)

    def _poll_batch(self, bid, batch):
        now = self.clock()
        age = now - batch["sent_at"]
        if age > SIM_CANCEL_AFTER and not batch.get("cancelled"):
            self._cancel_batch(bid, batch, age)
        expired = age > SIM_HARD_TIMEOUT
        try:
            response = self.client._request("GET", batch["url"])
        except Exception:  # noqa: BLE001
            batch["errors"] += 1
            if expired and batch["errors"] >= 3:
                self._dissolve(bid, final=True)
            else:
                batch["next_at"] = now + min(30 * batch["errors"], 300)
            return
        code = response.status_code
        if code == 401:
            self.client.login()
            batch["next_at"] = now + 5
            return
        if code == 404:
            batch["misses"] += 1
            if expired or batch["misses"] >= MISSES_BEFORE_RECONCILE:
                self._dissolve(bid, final=True)
            else:
                batch["next_at"] = now + 20
            return
        retry = P.num(response.headers.get("Retry-After"))
        if code == 429 or (code == 200 and retry):
            if expired:
                self._dissolve(bid, final=True)
            else:
                batch["next_at"] = now + max(retry or 30, 5)
            return
        if code != 200:
            batch["errors"] += 1
            batch["next_at"] = now + 30
            if batch["errors"] >= (3 if expired else 10):
                self._dissolve(bid, final=True)
            return
        try:
            data = response.json() or {}
        except ValueError:
            if expired:
                self._dissolve(bid, final=True)
            else:
                batch["next_at"] = now + 15
            return
        status, children = data.get("status"), list(data.get("children") or [])
        terminal = status in ("COMPLETE", "WARNING", "ERROR", "FAIL", "CANCELLED")
        if terminal and children and len(children) == len(batch["jobs"]):
            self._split(bid, batch, children)
        elif terminal or expired:                 # 子模拟数量对不上：不按位置猜，逐条查历史
            self._event("batch_unmatched", batch=bid, n=len(batch["jobs"]), children=len(children), status=status)
            self._dissolve(bid, final=True)
        else:
            batch["next_at"] = now + 10

    def _split(self, bid, batch, children):
        """父模拟完成：children 顺序 = 提交顺序，每个作业改为读自己的子模拟。"""
        now = self.clock()
        self.state["batches"].pop(bid, None)
        self.state.setdefault("pools", {})[bid] = {"jobs": list(batch["jobs"]), "found": {}, "t": now}
        for jid, child in zip(batch["jobs"], children):
            rec = self.state["inflight"].get(jid)
            if not rec or rec.get("batch") != bid:
                continue
            rec.pop("batch", None)
            url = simulation_url(str(child))
            rec.update(phase="poll", url=url or batch["url"], child=True, parent=batch["url"],
                       next_at=now, misses=0, errors=0, pool=bid)
            if not url:
                self._reconcile(self.jobs[jid], rec, final=True)
        self._progress()

    def _dissolve(self, bid, final):
        """批量回执失效：按完整表达式+设置逐条查 BRAIN 历史（不按位置猜）。"""
        batch = self.state["batches"].pop(bid, None) or {}
        for jid in batch.get("jobs", []):
            rec = self.state["inflight"].get(jid)
            if not rec or rec.get("batch") != bid:
                continue
            rec.pop("batch", None)
            rec["from_batch"] = bid
            if final:
                rec.update(phase="poll", url=batch.get("url"), child=True)
                self._reconcile(self.jobs[jid], rec, final=True)
            else:   # 投递状态未知：交给单条对账（找到接上，找不到重排）
                rec.update(phase="sending", next_at=self.clock())
        self.dirty = True

    def _poll_inflight(self):
        self._poll_batches()
        now = self.clock()
        for jid, rec in list(self.state["inflight"].items()):
            self._beat()
            # 2026-11-27 修：硬超时兜底。
            # 昨晚 10 条作业卡在 phase=sending、batch=None（投递请求发出后代理断开，
            # 既没回执也没 batch 记录），_poll_batches 碰不到它们，_reconcile 的 3 次重试
            # 每次只把 next_at 往后推 120 秒 —— 结果从 23:01 卡到 09:09（10 小时），
            # 6 个槽位全被这 10 条死作业占住，一条新字段都投不出去。
            # 现在不管什么 phase，只要超过 SIM_HARD_TIMEOUT 就强制释放：
            # 先按历史对账一次（尽力拿回已完成的结果），拿不到就标 UNVERIFIED 并重排。
            age = now - rec.get("sent_at", now)
            if age > SIM_HARD_TIMEOUT:
                job = self.jobs.get(jid)
                if job is not None:
                    found = None
                    try:
                        found = self._find_in_history(job, rec["sent_at"])
                    except Exception as error:  # noqa: BLE001  查历史失败也照样释放
                        self._event("hard_timeout_lookup_failed", job=jid,
                                    detail=f"{type(error).__name__}: {error}"[:120])
                    self.state["inflight"].pop(jid, None)
                    if found:
                        rec.update(phase="detail", alpha=found, next_at=now, detail_tries=0)
                        self._event("hard_timeout_recovered", job=jid, alpha=found)
                    else:
                        attempts = self.state["attempts"].get(jid, 0)
                        if attempts < MAX_REPOSTS:
                            self.state["attempts"][jid] = attempts + 1
                            self.state["pending"].insert(0, jid)
                            self._event("hard_timeout_requeue", job=jid, age=int(age), attempts=attempts + 1)
                        else:
                            self._record(job, "UNVERIFIED",
                                         detail=f"硬超时 {int(age // 60)} 分钟未回执，不再重投")
                    self.dirty = True
                    continue
                self.state["inflight"].pop(jid, None)
                self._event("hard_timeout_dropped", job=jid, age=int(age))
                self.dirty = True
                continue
            if rec.get("next_at", 0) > now or rec["phase"] == "batch":
                continue
            job = self.jobs[jid]
            if rec["phase"] == "sending":
                self._reconcile(job, rec, posting=True)
            elif rec["phase"] == "poll":
                self._poll_sim(job, rec)
            elif rec["phase"] == "detail":
                self._fetch_detail(job, rec)
            elif rec["phase"] == "await_pool":
                self._claim_pool(rec.get("pool"))

    def _poll_sim(self, job, rec):
        now = self.clock()
        age = now - rec["sent_at"]
        if age > SIM_CANCEL_AFTER and not rec.get("cancelled") and rec.get("url"):
            rec["cancelled"] = now                      # 30 分钟纪律：单条同样主动 DELETE
            try:
                rec["cancel_code"] = self.client._request("DELETE", rec["url"]).status_code
            except Exception as error:  # noqa: BLE001
                rec["cancel_code"] = type(error).__name__
            self._event("sim_cancelled", job=job["job"], age=int(age), code=rec["cancel_code"])
            self.dirty = True
        expired = age > SIM_HARD_TIMEOUT
        # 收到老回执时仍先读原 URL，停机期间完成的作业可直接取得 Alpha ID。
        try:
            response = self.client._request("GET", rec["url"])
        except Exception:  # noqa: BLE001
            rec["errors"] += 1
            if expired and rec["errors"] >= 3:
                self._reconcile(job, rec, final=True)
            else:
                rec["next_at"] = now + min(30 * rec["errors"], 300)
            return
        code = response.status_code
        if code == 401:
            self.client.login()
            rec["next_at"] = now + 5
            return
        if code == 404:
            rec["misses"] += 1
            if expired or rec["misses"] >= MISSES_BEFORE_RECONCILE:
                self._reconcile(job, rec, final=True)
            else:
                rec["next_at"] = now + 20
            return
        retry = P.num(response.headers.get("Retry-After"))
        if code == 429 or (code == 200 and retry):
            rec["next_at"] = now + max(retry or 30, 5)
            if expired and now - rec.setdefault("expired_seen_at", now) >= 120:
                self._reconcile(job, rec, final=True)
                return
            if age > SIM_SOFT_TIMEOUT and not rec.get("soft_checked"):
                rec["soft_checked"] = True
                self._reconcile(job, rec)
            return
        if code != 200:
            rec["errors"] += 1
            rec["next_at"] = now + 30
            if rec["errors"] >= (3 if expired else 10):
                self._reconcile(job, rec, final=True)
            return
        try:
            data = response.json()
        except ValueError:
            if expired:
                self._reconcile(job, rec, final=True)
            else:
                rec["next_at"] = now + 15
            return
        status = (data or {}).get("status")
        if data.get("alpha"):
            rec.update(phase="detail", alpha=data["alpha"], next_at=now, detail_tries=0)
            self._fetch_detail(job, rec)
        elif status in ("ERROR", "FAIL", "CANCELLED"):
            # 🔴 2026-11-28 修（Claude 审查）：原来这里一律记 PERMANENT（终态、进判重、永不重投）。
            # 两个后果：
            #   ① 回测器自己按 30 分钟纪律发过 DELETE（上面 rec["cancelled"]），下一次轮询读到
            #      CANCELLED 就被永久判死 —— 而这恰恰是「我们主动取消」不是「表达式有问题」。
            #      总纲 P19 写的是「取消后照旧按历史对账，平台若已完成仍能拿回结果」。
            #   ② 平台偶发 ERROR 也不重试，直接永久拉黑这条表达式。
            # 现在：自己取消的 / 平台 CANCELLED 的先走历史对账（可能已经跑完）；ERROR/FAIL 重投一次。
            if rec.get("cancelled") or status == "CANCELLED":
                self._event("sim_cancelled_reconcile", job=job["job"], status=status)
                self._reconcile(job, rec, final=True)
            elif rec.get("err_retries", 0) < 1 and not expired:
                rec["err_retries"] = rec.get("err_retries", 0) + 1
                self._event("sim_error_retry", job=job["job"],
                            detail=str(data.get("message") or status)[:160])
                jid = job["job"]
                attempts = self.state["attempts"].get(jid, 0)
                self.state["inflight"].pop(jid, None)
                if attempts < MAX_REPOSTS:
                    self.state["attempts"][jid] = attempts + 1
                    self.state["pending"].insert(0, jid)
                else:
                    self._record(job, "UNVERIFIED",
                                 detail=f"平台 {status} 且已重投 {attempts} 次，不再投")
                self.dirty = True
            else:
                self._record(job, "PERMANENT", sim=rec["url"],
                             detail=str(data.get("message") or status)[:300])
        elif expired or status in ("COMPLETE", "WARNING"):
            self._reconcile(job, rec, final=True)
        else:
            rec["next_at"] = now + 10

    def _fetch_detail(self, job, rec):
        now = self.clock()
        try:
            response = self.client._request("GET", f"{API}/alphas/{rec['alpha']}")
        except Exception:  # noqa: BLE001
            response = None
        if response is not None and response.status_code == 401:
            self.client.login()
        ok = (response is not None and response.status_code == 200
              and not response.headers.get("Retry-After"))
        detail = None
        if ok:
            try:
                detail = condense_detail(response.json())
            except ValueError:
                detail = None
        if not detail or None in (detail["sharpe"], detail["fitness"], detail["turnover"]):
            rec["detail_tries"] = rec.get("detail_tries", 0) + 1
            if rec["detail_tries"] >= 8:
                self._record(job, "UNVERIFIED", alpha=rec["alpha"], sim=rec.get("url"),
                             detail="模拟已完成但取不到完整指标")
            else:
                rec["next_at"] = now + 20
            return
        if self._matches(job, detail):
            self._record_ok(job, rec["alpha"], detail, rec.get("url"))
            return
        self._log_mismatch(job, rec, detail)
        pool = (self.state.get("pools") or {}).get(rec.get("pool"))
        key = self._observed_key(job, detail)
        if pool is None or not key:
            self._record(job, "UNVERIFIED", alpha=rec["alpha"], sim=rec.get("url"),
                         detail="回读表达式或设置与作业不一致")
            return
        # 批量里子回执顺序变了：这条 alpha 属于同批另一个作业。放进池子，按「表达式+设置」认领。
        pool["found"].setdefault(key, {"alpha": rec["alpha"], "detail": detail, "sim": rec.get("url")})
        rec.update(phase="await_pool", next_at=now + 30, await_since=rec.get("await_since") or now)
        self._event("batch_reordered", job=job["job"], alpha=rec["alpha"], batch=rec.get("pool"))
        self._claim_pool(rec.get("pool"))

    def _log_mismatch(self, job, rec, detail):
        """回读的 alpha 和作业对不上时，把差在哪里写进 mismatch.jsonl（表达式原文、分词是否相同、每项设置差异）。"""
        observed = detail.get("settings") or {}
        diff = {k: {"job": v, "platform": observed.get(k)} for k, v in job["settings"].items()
                if k in observed and observed.get(k) != v}
        try:
            same_tokens = tokenize(detail.get("code") or "") == tokenize(job["case"]["expr"])
        except UnparseableExpression:
            same_tokens = None
        append_jsonl(self.run_dir / "mismatch.jsonl", {
            "ts": iso(self.clock()), "job": job["job"], "alpha": rec.get("alpha"), "batch": rec.get("pool"),
            "dataset": job["case"].get("dataset"), "field": (job["case"].get("fields") or [None])[0],
            "job_expr": job["case"]["expr"], "platform_code": detail.get("code"), "same_tokens": same_tokens,
            "settings_diff": diff, "platform_only_settings": sorted(k for k in observed if k not in job["settings"]),
            "missing_in_platform": sorted(k for k in job["settings"] if k not in observed)})

    def _observed_key(self, job, detail):
        observed = detail.get("settings") or {}
        merged = {k: observed.get(k, v) for k, v in job["settings"].items()}   # 平台没回的设置按作业的算
        try:
            return job_key(detail.get("code") or "", merged, "REGULAR")
        except UnparseableExpression:
            return None

    def _matches(self, job, detail):
        if job.get("jobkey"):
            return self._observed_key(job, detail) == job["jobkey"]
        try:                                   # 老作业没有作业键：退回只比表达式
            return tokenize(detail.get("code") or "") == tokenize(job["case"]["expr"])
        except UnparseableExpression:
            return False

    def _record_ok(self, job, alpha, detail, sim):
        actual_checks = detail.get("checks") or {}
        check_rows = [dict(name=k, result=v[0], value=v[1] if len(v)>1 else None,
                           limit=v[2] if len(v)>2 else None) for k,v in actual_checks.items() if isinstance(v,list) and v]
        self._record(job, "OK", alpha=alpha, sim=sim, checks=check_rows,
                     fails=sorted(c["name"] for c in check_rows if c["result"]=="FAIL") if check_rows else None,
                     checks_observed_at=iso(self.clock()),
                     **{k: detail[k] for k in ("sharpe", "fitness", "turnover", "margin_bp",
                                               "long", "short", "mode")})

    def _claim_pool(self, bid):
        pools = self.state.get("pools") or {}
        pool = pools.get(bid)
        if pool is None:
            return
        now = self.clock()
        live = [j for j in pool["jobs"] if j in self.state["inflight"]]
        for jid in live:
            rec = self.state["inflight"][jid]
            hit = pool["found"].get(self.jobs[jid].get("jobkey"))
            if rec["phase"] == "await_pool" and hit and not hit.get("used"):
                hit["used"] = jid
                self._record_ok(self.jobs[jid], hit["alpha"], hit["detail"], hit.get("sim"))
        live = [j for j in pool["jobs"] if j in self.state["inflight"]]
        waiting = [j for j in live if self.state["inflight"][j]["phase"] == "await_pool"]
        stale = [j for j in waiting if now - self.state["inflight"][j].get("await_since", now) > 1800]
        if waiting and (len(waiting) == len(live) or stale):   # 同批都读完了还没认领到：按历史对账
            for jid in (waiting if len(waiting) == len(live) else stale):
                rec = self.state["inflight"][jid]
                rec["phase"] = "poll"
                self._reconcile(self.jobs[jid], rec, final=True)
        if not any(j in self.state["inflight"] for j in pool["jobs"]):
            pools.pop(bid, None)
        self.dirty = True

    def _recent_alphas(self):
        now = self.clock()
        if now - self._history[0] < 60:
            return self._history[1]
        # 🔴 2026-11-28 修（用户审查）：原来只取最近 100 条。6 槽 × 7 条批量时，
        # 100 条几分钟就被新 alpha 冲掉，对账窗口内明明存在的结果也会「查不到」⇒ 误判没投成。
        # 现在按页取 HISTORY_PAGES×100 条，够覆盖一个 35 分钟对账窗口内的产量。
        rows = []
        for page in range(HISTORY_PAGES):
            try:
                response = self.client._request(
                    "GET", f"{API}/users/self/alphas?limit=100&offset={page * 100}&order=-dateCreated")
                chunk = response.json().get("results", []) if response.status_code == 200 else []
            except Exception:  # noqa: BLE001
                chunk = []
            rows.extend(chunk)
            if len(chunk) < 100:
                break
        self._history = (now, rows)
        return rows

    def _find_in_history(self, job, since):
        for alpha in self._recent_alphas():
            code = (alpha.get("regular") or {}).get("code")
            observed = {k: (alpha.get("settings") or {}).get(k) for k in job["settings"]}
            try:
                key = job_key(code or "", observed, alpha.get("type") or "REGULAR")
            except UnparseableExpression:
                continue
            created = parse_time(alpha.get("dateCreated"))
            if key == job["jobkey"] and (created is None or created >= since - 900):
                return alpha.get("id")
        return None

    def _reconcile(self, job, rec, posting=False, final=False):
        """按完整表达式+设置查 BRAIN 历史。找到 ⇒ 接上；找不到 ⇒ 重排或 UNVERIFIED。返回是否已结案。"""
        now = self.clock()
        alpha = self._find_in_history(job, rec["sent_at"])
        if alpha:
            rec.update(phase="detail", alpha=alpha, next_at=now, detail_tries=0)
            self._event("reconciled", job=job["job"], alpha=alpha)
            return False
        if posting:
            rec["recon"] = rec.get("recon", 0) + 1
            # 🔴 2026-11-28 修（用户审查）：原来 3 次 × 120 秒 = 6 分钟就重投。
            # 现在按「投出去多久了」判，窗口 RECON_WINDOW(35min) 必须大于模拟软超时(30min)，
            # 否则慢模拟会被当成没投成，重复投递（实测 558 组同表达式同模式重复）。
            waited = now - rec["sent_at"]
            if waited < RECON_WINDOW:
                rec["next_at"] = now + 120
                return False
            attempts = self.state["attempts"].get(job["job"], 0)
            self.state["inflight"].pop(job["job"], None)
            # 注意：**平台不会对同 payload 去重**（558 组实测），所以这里是真重复投递，
            # 只在前面的窗口确实等满了、历史里仍然没有时才做，且总次数受 MAX_REPOSTS 限制。
            if attempts < MAX_REPOSTS:
                self.state["attempts"][job["job"]] = attempts + 1
                self.state["pending"].insert(0, job["job"])
                self._event("requeue", job=job["job"], reason=rec.get("detail"),
                            waited=int(waited), recon=rec["recon"])
                return True
            self._record(job, "UNVERIFIED",
                         detail=f"投递后 {int(waited // 60)} 分钟历史仍无匹配，已重投 {attempts} 次，不再投")
            return True
        if final:
            self._record(job, "UNVERIFIED", sim=rec.get("url"),
                         detail="回执失效（404/超时/无 alpha），BRAIN 历史未匹配，待人工核验")
            return True
        return False

    # ---------------------------------------------------------------- 免槽检查（PC/SC/逐年/详情）
    def _request_check(self, kind, alpha, family):
        key = f"{kind}:{alpha}"
        now = self.clock()
        old = self.state["checks"].get(key)
        if old is None or (old.get("done") and old.get("value") is None and kind in LONG_CHECK):
            # 2026-11-28 修：以前 done=True 且 value=None 的检查会被永久缓存，
            # 第二次再要 PC 时直接拿这条死记录当答案（永远 None）。改成重新排队再算一次。
            self.state["checks"][key] = {"kind": kind, "alpha": alpha, "family": family,
                                         "created": now, "next_at": now, "tries": 0,
                                         "done": False, "value": None}
            self.dirty = True
        return key

    # ---------------------------------------------------------------- 本地 SC（tools/local_corr.py）
    def _sc_mode(self):
        """platform / shadow / local。auto：validate-sc 或影子对比通过前 shadow，通过后 local。"""
        if self.sc_mode_arg != "auto":
            return self.sc_mode_arg
        ok, _ = LC.sc_validated(self.runs / "_local_sc_validated.json")
        return "local" if ok else "shadow"

    def _final_kinds(self):
        return self._final_kinds_sc() + (("submit_check",) if P.prof("submit_check") else ())

    def _final_kinds_sc(self):
        """终审要读的检查，顺序即请求顺序。

        🔴 2026-11-28 用户定：**先自检 SC（本地优先）且确认 FULL，再去查 PC**。
        所以 SC 类检查必须排在 pc 前面 —— 原来 pc 在第二位、sc 在第三位，
        导致 PC 请求发出时 SC 检查还没建，_pc_ready 会一直延后到超时，PC 永远读不到。
        """
        return ("detail", "sc_local", "pc", "yearly")

    def _do_local_sc(self, check):
        now, alpha = self.clock(), check["alpha"]
        if now - check["created"] > CHECK_TIMEOUT["sc_local"]:
            check["blocked_basic"] = True
            return self._finish_check(check, None)
        detail = (self.state["checks"].get(f"detail:{alpha}") or {}).get("value")
        if not detail:
            self._request_check("detail", alpha, check.get("family"))
            check["next_at"] = now + 30
            return
        own_detail = self.state["checks"].get(f"detail:{alpha}") or {}
        try:
            fresh_detail = 0 <= now-datetime.fromisoformat(own_detail.get("finished", "")).timestamp() < 21600
        except (TypeError, ValueError):
            fresh_detail = False
        if not fresh_detail:
            own_detail.update(done=False, value=None, created=now, next_at=now, tries=0)
            check["next_at"] = now + 30
            return
        present = detail.get("checks") or {}
        if any((present.get(n) or [None])[0] != "PASS" for n in P.REQUIRED_CHECKS):
            if any((v or [None])[0] in ("FAIL", "WARNING") for v in present.values()):
                check["blocked_basic"] = True
                return self._finish_check(check, None)
            check["next_at"] = now + 60
            return
        if detail.get("color") == "RED" or detail.get("status") != "UNSUBMITTED" or (detail.get("mode") or "").upper() != "FULL" or any((v or [None])[0] == "FAIL" for v in present.values()):
            check["blocked_basic"] = True
            return self._finish_check(check, None)
        from delivery_quality import evaluate
        if not evaluate(detail)["meets"]:
            check["blocked_basic"] = True
            check["blocked_quality_target"] = True
            return self._finish_check(check, None)
        check["tries"] += 1
        expired = now - check["created"] > CHECK_TIMEOUT["sc_local"]
        region = self.settings.get("region") or "USA"
        try:
            meta = LC.refresh_submitted(self.client, max_age=1800, path=self.runs / "_submitted_meta.json")
            pool = [a for a in LC.same_region(meta, region) if a not in self._pnl_failed]
            missing = [a for a in pool if self._pnl_sub.get(a) is None]
            for aid in missing[:5]:            # 一次最多补 5 条，不卡主循环
                self._beat()
                status, value = LC.fetch_pnl_once(self.client, aid)
                if status == "ok":
                    self._pnl_sub.put(aid, value)
                elif status == "fail":
                    self._pnl_failed.add(aid)
            self._pnl_sub.save()
            if any(self._pnl_sub.get(a) is None and a not in self._pnl_failed for a in pool):
                if expired:
                    return self._finish_check(check, None)
                check["next_at"] = now + 5
                return None
            status, series = LC.fetch_pnl_once(self.client, alpha)
        except Exception as exc:  # noqa: BLE001  本地算失败不影响主循环，回退平台
            check["error"] = f"{type(exc).__name__}: {exc}"[:200]
            if expired or check["tries"] >= 20:
                return self._finish_check(check, None)
            check["next_at"] = now + 30
            return None
        if status == "wait":
            if expired:
                return self._finish_check(check, None)
            check["next_at"] = now + min(float(series), 30)
            return None
        if status == "fail":
            check["error"] = series
            return self._finish_check(check, None)
        unfetched = [a for a in LC.same_region(meta, region) if a in self._pnl_failed]
        result = LC.local_sc(series, meta, self._pnl_sub, region, exclude=alpha)
        from sc_refresh import pool_fingerprint
        expected = len([a for a in LC.same_region(meta, region) if a != alpha])
        check["pool_fingerprint"] = pool_fingerprint(meta, region)
        check["expected"] = expected
        check["local"] = {"expected": expected, "compared": result["compared"], "unfetched": len(unfetched), "uncomparable": expected-result["compared"], "top": result["top"][:3]}
        # 有已提交 alpha 的 PnL 拿不到，或一条都没比上 ⇒ 结果不完整，宁可回退平台
        value = result["max"] if expected > 0 and result["compared"] == expected and not unfetched else None
        return self._finish_check(check, value)

    def _sc_followup(self, check):
        """影子对比记 sc_compare.jsonl，据此自动开启/撤销本地 SC；本地 SC 失败时回退平台 SC。"""
        kind, alpha = check["kind"], check["alpha"]
        if kind == "sc_local" and check["value"] is None:
            return  # UNKNOWN is never replaced by a platform SC result.
        other = self.state["checks"].get(f"{'sc' if kind == 'sc_local' else 'sc_local'}:{alpha}")
        if not other or not other["done"]:
            return
        platform, local = (check, other) if kind == "sc" else (other, check)
        if platform["value"] is None or local["value"] is None:
            return
        diff = round(local["value"] - platform["value"], 4)
        append_jsonl(self.run_dir / LC.SC_COMPARE, {"ts": iso(self.clock()), "alpha": alpha,
                                                    "platform": platform["value"], "local": local["value"],
                                                    "diff": diff, "local_detail": local.get("local")})
        rows = [r for r in read_jsonl(self.run_dir / LC.SC_COMPARE) if r.get("diff") is not None][-10:]
        path = self.runs / "_local_sc_validated.json"
        ok, current = LC.sc_validated(path)
        good = len(rows) >= LC.SC_MIN_N and max(abs(r["diff"]) for r in rows) <= LC.SC_MAX_DIFF
        if abs(diff) > LC.SC_MAX_DIFF and ok:
            save_json(path, {"ok": False, "source": "machine", "ts": iso(self.clock()),
                             "reason": f"{alpha} 本地 {local['value']:.4f} 与平台 {platform['value']:.4f} 差 {diff}"})
            self._event("sc_local_revoked", alpha=alpha, diff=diff)
        elif good and not ok:
            save_json(path, {"ok": True, "source": "machine", "ts": iso(self.clock()), "n": len(rows),
                             "max_abs_diff": max(abs(r["diff"]) for r in rows), "threshold": LC.SC_MAX_DIFF})
            self._event("sc_local_enabled", n=len(rows))

    def _poll_checks(self, budget=4):
        now = self.clock()
        due = sorted((c for c in self.state["checks"].values()
                      if not c["done"] and c["next_at"] <= now
                      and not (c["kind"] == "pc" and
                               (self.run_dir / "PAUSE_PC_CHECKS").exists())),
                     key=lambda c: c["next_at"])
        for check in due[:budget]:
            self._beat()
            self._do_check(check)

    def _finish_check(self, check, value):
        check.update(done=True, value=value, finished=iso(self.clock()))
        append_jsonl(self.run_dir / "checks.jsonl", {k: check[k] for k in (
            "kind", "alpha", "family", "tries", "value", "finished")})
        if check["kind"] in ("sc", "sc_local"):
            self._sc_followup(check)
        self._progress()

    def _pc_ready(self, alpha):
        """查 PC 的前置检查。返回 (ok, reason_code, why)。

        reason_code 是结构化原因（Claude 审查：用文案 `"冷却中" in why` 匹配太脆，
        谁改一下措辞就失效）。调用方按 code 决定「延后」还是「直接结案」：
            NOT_FULL     这条不是 FULL ⇒ 永远不该查，结案
            SC_OVER      本地 SC 已超线 ⇒ PC 再好也交不了，结案
            COOLING      冷却中 ⇒ 等 _retry_cooled_pc 唤醒，结案
            OK           —
        """
        # ① FULL
        rec = next((r for r in self.results.values() if r.get("alpha") == alpha), None)
        if rec is not None and rec.get("mode"):
            if str(rec.get("mode")).upper() != "FULL":
                return False, "NOT_FULL", f"不是 FULL（{rec.get('mode')}）"
        # ② 硬项必须零 FAIL（用户 2026-11-28 实践）：**网站的 PC 只有其他检查全过才给值**。
        #    对已经有 FAIL 的 alpha 去读 PC 是白费请求，还会吃限流额度。
        own_checks = self.state["checks"].get(f"detail:{alpha}") or {}
        detail = own_checks.get("value") or {}
        fails = [n for n, item in (detail.get("checks") or {}).items()
                 if isinstance(item, (list, tuple)) and item and item[0] == "FAIL"]
        # 未知不是通过：先拿详情，再要求基础检查明确 PASS。
        if not detail:
            self._request_check("detail", alpha, None)
            return False, "WAIT_DETAIL", "等待基础指标详情"
        if (detail.get("mode") or "").upper() != "FULL":
            return False, "NOT_FULL", "完整 FULL 详情未确认"
        if detail.get("color") == "RED" or detail.get("status") != "UNSUBMITTED":
            return False, "HAS_FAIL", "用户标红、已提交或状态未知，停止 PC"
        try:
            fresh = 0 <= self.clock()-datetime.fromisoformat(own_checks.get("finished", "")).timestamp() < 21600
        except (TypeError, ValueError):
            fresh = False
        if not fresh:
            own_checks.update(done=False, value=None, created=self.clock(), next_at=self.clock(), tries=0)
            return False, "WAIT_DETAIL", "等待新鲜详情"
        present = detail.get("checks") or {}
        required = P.REQUIRED_CHECKS
        if any((present.get(n) or [None])[0] != "PASS" for n in required):
            return False, "HAS_FAIL" if fails else "WAIT_BASIC", "基础指标尚未全部 PASS"
        if detail and fails:
            return False, "HAS_FAIL", f"还有 {len(fails)} 项 FAIL（{','.join(fails[:2])}），PC 不会给值"
        from delivery_quality import evaluate
        if not evaluate(detail)["meets"]:
            return False, "QUALITY_TARGET", "未达普通RA指标初筛线1.58/1.0，先交调优，不查PC"
        # ③ 本地 SC 超线 ⇒ 不值得查 PC
        local_sc = (self.state["checks"].get(f"sc_local:{alpha}") or {}).get("value")
        if P.num(local_sc) is None:
            self._request_check("sc_local", alpha, None)
            return False, "WAIT_LOCAL_SC", "等待本地 SC，未知不能放行 PC"
        local_check = self.state["checks"].get(f"sc_local:{alpha}") or {}
        from sc_refresh import pool_fingerprint
        meta = read_json(self.runs / "_submitted_meta.json", {})
        expected = len([a for a in LC.same_region(meta, self.settings.get("region")) if a != alpha])
        local = local_check.get("local") or {}
        try:
            fresh_sc = 0 <= self.clock()-datetime.fromisoformat(local_check.get("finished", "")).timestamp() < 21600
        except (TypeError, ValueError):
            fresh_sc = False
        if not (fresh_sc and 0 <= self.clock()-float(meta.get("updated") or 0) < 1800 and local_check.get("done") and expected > 0 and local_check.get("expected") == expected and local.get("compared") == expected and local.get("unfetched") == 0 and local.get("uncomparable") == 0 and local_check.get("pool_fingerprint") == pool_fingerprint(meta, self.settings.get("region"))):
            local_check.update(done=False, value=None, created=self.clock(), next_at=self.clock(), tries=0)
            return False, "WAIT_LOCAL_SC", "等待当前池完整本地 SC"
        if local_sc is not None and P.num(local_sc) is not None and P.num(local_sc) > P.SC_OK:
            return False, "SC_OVER", f"本地 SC {P.num(local_sc):.3f} 已超 0.70，PC 无意义"
        # ③ 冷却期 —— 但 _retry_cooled_pc 标记 probing 的那一次要放行
        cool = (self.state.get("pc_cooldown") or {}).get(alpha)
        if cool and cool.get("probing"):
            return True, "OK", ""                           # 探测放行（不改 until）
        if cool and self.clock() < cool.get("until", 0):
            return False, "COOLING", f"冷却中（还剩 {int((cool['until'] - self.clock()) / 60)} 分钟）"
        return True, "OK", ""

    def _pc_blank(self, alpha):
        """PC 连续空 body：记一次并安排冷却。返回是否已放弃这条。"""
        key = f"pc:{alpha}"
        check = self.state["checks"].get(key)
        if check is None:
            return False
        check["blank"] = check.get("blank", 0) + 1
        if check["blank"] < PC_BLANK_GIVE_UP:
            return False
        # 收手：进冷却，指数退避
        cool = self.state.setdefault("pc_cooldown", {})
        prev = cool.get(alpha) or {}
        rounds = prev.get("rounds", 0) + 1
        wait = min(PC_COOLDOWN * (2 ** (rounds - 1)), PC_COOLDOWN_MAX)
        cool[alpha] = {"until": self.clock() + wait, "rounds": rounds}
        self._event("pc_cooled", alpha=alpha, blanks=check["blank"],
                    wait_min=int(wait // 60), round=rounds)
        self._finish_check(check, None)
        return True

    def _do_check(self, check):
        now = self.clock()
        kind, alpha = check["kind"], check["alpha"]
        if kind == "sc_local":
            return self._do_local_sc(check)
        if kind == "sc":
            return self._finish_check(check, None)  # Legacy platform SC cannot replace complete local SC.
        # 查 PC 前先自检（用户 2026-11-28）
        if kind == "pc":
            ok, code, why = self._pc_ready(alpha)
            if not ok:
                self.state.setdefault("pc_skipped", {})[alpha] = why
                # 🔴 2026-11-28：按**结构化 code** 决定去留，不靠文案匹配（太脆）。
                # NOT_FULL / SC_OVER / COOLING / HAS_FAIL 都不会自己变好 ⇒ 直接结案；
                # （HAS_FAIL 理论上会变好 —— 但如果这条还在 FAIL，PC 本来也读不出值）
                if code in ("NOT_FULL", "SC_OVER", "COOLING", "HAS_FAIL", "QUALITY_TARGET"):
                    self._finish_check(check, None)
                elif now - check["created"] > CHECK_TIMEOUT[kind]:
                    self._finish_check(check, None)
                else:
                    check["next_at"] = now + 60
                return
        url = {"pc": f"{API}/alphas/{alpha}/check",
               "sc": f"{API}/alphas/{alpha}/correlations/self",
               "yearly": f"{API}/alphas/{alpha}/recordsets/yearly-stats",
               "detail": f"{API}/alphas/{alpha}",
               "submit_check": f"{API}/alphas/{alpha}/check"}[kind]
        check["tries"] += 1
        expired = now - check["created"] > CHECK_TIMEOUT[kind]
        try:
            response = self.client._request("GET", url)
        except Exception:  # noqa: BLE001
            if expired:
                self._finish_check(check, None)
            else:
                check["next_at"] = now + 30
            return
        if response.status_code == 401:
            self.client.login()
            check["next_at"] = now + 5
            return
        retry = P.num(response.headers.get("Retry-After"))
        if retry:
            if expired:
                self._finish_check(check, None)
            else:   # Retry-After 常给 1 秒，PC 实际要算十几分钟：自己退避
                check["next_at"] = now + max(retry, min(5 + 3 * check["tries"], 60))
            return
        if response.status_code != 200:
            # 2026-11-28 修：pc/sc/submit_check 只按超时放弃，不再按「试了 8 次」放弃。
            # 实测 16/17 条 PC 检查都以 None 收场，根因就是这条：4 个槽并发时 429 极常见，
            # 8 次非 200（每次隔 30 秒≈4 分钟）就被判死，而 PC 本身要算十几分钟。
            # PC 读不到 ⇒ pc_effects 全是空账、sibling 杠杆永远不触发，等于整条降 PC 链路是哑的。
            if expired or (check["tries"] >= 8 and kind not in LONG_CHECK):
                self._finish_check(check, None)
            else:
                check["next_at"] = now + (45 if kind in LONG_CHECK else 30)
            return
        if not (response.text or "").strip():          # 200 空 body = 还在算
            # 🔴 2026-11-28：pc 连续空 body 到上限 ⇒ 冷却收手，不再每 15 秒撞一次（P22）。
            if kind == "pc" and self._pc_blank(alpha):
                return
            if expired:
                self._finish_check(check, None)
            else:
                check["next_at"] = now + 15
            return
        try:
            data = response.json()
        except ValueError:
            self._finish_check(check, None)
            return
        value = self._parse_check(kind, data)
        if value is None and kind in ("pc", "sc", "submit_check") and not expired:
            check["next_at"] = now + 30
            return
        self._finish_check(check, value)

    @staticmethod
    def _parse_check(kind, data):
        if kind == "detail":
            return condense_detail(data)
        if kind == "submit_check":
            checks = ((data or {}).get("is") or {}).get("checks")
            if not checks:
                return None
            return {c["name"]: [c.get("result"), c.get("value"), c.get("limit")] for c in checks if c.get("name")}
        if kind == "yearly":
            yi, si = schema_column(data, "year"), schema_column(data, "sharpe")
            if yi is None or si is None:
                return None
            return [[r[yi], r[si]] for r in data.get("records") or [] if len(r) > max(yi, si)]
        if kind == "pc":
            checks = (((data or {}).get("is") or {}).get("checks") or (data or {}).get("checks") or [])
            pc = next((c for c in checks if isinstance(c, dict) and c.get("name") == "PROD_CORRELATION"), {})
            raw = pc.get("value")
            return P.num(raw) if pc.get("result") in ("PASS", "FAIL") and type(raw) in (int, float) else None
        value = P.num((data or {}).get("max"))
        if value is None and kind == "sc":
            ci = schema_column(data, "correlation")
            if ci is not None:
                values = [P.num(r[ci]) for r in data.get("records") or [] if len(r) > ci]
                values = [v for v in values if v is not None]
                value = max(values) if values else None
        return value

    # ---------------------------------------------------------------- 循环
    def _watchdog(self):
        now = self.clock()
        idle = now - self.state["last_progress"]
        if self.state["inflight"] and idle > STALL_WARN and now - self.state["stall_alerted"] > 600:
            self.state["stall_alerted"] = now
            self._event("stall", idle_min=round(idle / 60), inflight=len(self.state["inflight"]))
            if idle > STALL_ALERT:
                (self.run_dir / "ALERT.txt").write_text(
                    f"{iso(now)} 已 {idle / 60:.0f} 分钟无回执，在途 {len(self.state['inflight'])} 条。"
                    "检查网络/代理/平台公告；进程会继续对账，不会无限等待单条。\n", encoding="utf-8")

    def _write_progress(self):
        closed = Counter(c["verdict"] for c in self.state["closed"].values())
        # 2026-11-27：面板上的「还能投多少」原来只看本地计数，而本地只数【成功投递】的作业，
        # 被 429 打回的请求一条都不算 —— 昨晚平台已经归零，面板还显示剩 1895 条，直接误导。
        # 现在把平台响应头里的真实读数（X-Ratelimit-Remaining/Limit）一并写出去，前端优先显示它。
        rl = self.state.get("ratelimit") or {}
        rl_age = int(self.clock() - rl["at"]) if rl.get("at") else None
        save_json(self.run_dir / "progress.json", {
            "updated": iso(self.clock()), "slots": self.slots, "capacity": self._capacity(),
            "inflight": self._slots_used(), "inflight_jobs": len(self.state["inflight"]),
            "batch": self.batch, "quota_left": self._quota_left(), "pending": len(self.state["pending"]),
            "postable": self._postable(),
            "dataset_supply": self.state.get("dataset_supply"),
            "quota_mode": "free" if self._quota_left() <= 0 else "paid",
            # 平台真值（None = 还没读到过）
            "platform_remaining": rl.get("remaining"),
            "platform_limit": rl.get("limit"),
            "platform_read_age": rl_age,
            "platform_blocked_at": self.state.get("quota_blocked_at"),
            "profile": self.profile.get("kind"), "region": self.settings.get("region"),
            "universe": self.settings.get("universe"),
            "directive_ops": sorted(P.DIRECTIVE_OPS), "priority_left": len(self.ai["priority"]),
            "free_cursor": self.state.get("free_cursor", 0), "free_total": len(self.free_queue),
            "free_list": bool(self.free_set), "free_list_fetched": self.free_info.get("fetched"),
            "free_supply": self.state.get("free_supply"),
            "free_posted_today": self._count("posted") - self._count("paid"),
            "active_families": len(self._active()), "cursor": self.state["cursor"],
            "plan_fields": len(self.plan["fields"]), "posted_today": self._count("posted"),
            "sc_mode": self._sc_mode(),
            "paid_today": self._count("paid"), "daily_cap": self.daily_cap,
            "last_progress": iso(self.state["last_progress"]), "verdicts": dict(closed),
            "skipped": self.state["skipped"],
            "stages": dict(Counter(f["stage"] for f in self._active())),
            "ai": {"paused": self.ai["paused"], "slot_cap": self.ai["slot_cap"],
                   "briefs": len(list((self.ai_dir / "briefs").glob("*.json"))),
                   "requests_open": len([d for d in self.ai["requested"]
                                         if not (self.ai_dir / "briefs" / f"{d}.json").exists()]),
                   "disabled_levers": sorted(self.ctx.get("disabled") or []),
                   "lever_stats": {k: {"n": v["n"], "mean_drop": round(v["drop"] / v["n"], 4) if v["n"] else None,
                                       "pass": v["pass"]} for k, v in self.ai["lever_stats"].items()},
                   "lever_by_dataset": {
                       dataset: {lever: {"n": v["n"], "mean_drop": round(v["drop"] / v["n"], 4),
                                         "pass": v["pass"]}
                                 for lever, v in levers.items() if v["n"]}
                       for dataset, levers in self.ai["lever_by_dataset"].items()},
                   "directives_read": self.ai["dir_offset"]}})

    def finished(self):
        if self.plan.get("injection_only"):
            return False  # Keep reading injected experiments even with an empty field plan.
        return (self.state["cursor"] >= len(self.plan["fields"]) and not self.ai["priority"]
                and not self._active()
                and not self.state["inflight"] and not self.state["pending"])

    def idle(self):
        """计划与免费池都跑完、手上没有在途作业：不是结束，是【等活】。

        2026-11-26 用户要求「回测不能停」后改：原来 finished() 会直接 return 0 退出，
        watchdog 见 exit_code==0 也跟着 return，整条线彻底停死（18:29 实测额度还剩 2855）。
        现在改成：没活可干时原地待命，每分钟重读一次计划 ——
        这样 AI 用 add_fields 注入字段、或 13:00 额度刷新后，不用人管就能自动接着跑。
        """
        if not self.finished():
            return False
        # 免费池还有剩、且额度或免费模式允许 ⇒ 说明 _top_up 还没走到，不该待命
        if len(self.free_queue) - self.state.get("free_cursor", 0) >= 50:
            return False
        return True

    def step(self):
        self._beat(force=True)
        before = self.state["last_progress"]
        self._poll_ai()
        self._poll_inflight()
        self._poll_checks()
        while self._advance():
            pass
        self._maybe_reload_plan()
        if ((self.plan.get('coverage_campaign') or {}).get('enabled') and not self.ai.get('paused')
                and self.clock() >= getattr(self, '_dataset_supply_error_until', 0)):
            try:
                from dataset_supply import DatasetSupply
                if not hasattr(self, '_dataset_supply'):
                    self._dataset_supply = DatasetSupply(self.root, self.client, self.clock)
                supply = self._dataset_supply.tick(self.plan, self.state, self.settings)
                if supply.get('fields'):
                    error = self._add_fields({'fields': supply['fields'], 'front': True, 'source': 'hkg_dataset_coverage'})
                    if not error or error == '这些字段都已经开过或测过':
                        self._dataset_supply.ack(supply['dataset'])
                self.state['dataset_supply'] = {k:v for k,v in supply.items() if k!='fields'}
            except Exception as error:
                self._dataset_supply_error_until = self.clock() + 300
                self.state['dataset_supply'] = {'status':'WAIT_METADATA','error_type':type(error).__name__}
        self._retry_cooled_pc()
        self._score_handoffs()
        self.state['theme_required']=bool(self.plan.get('theme_required'))
        self.state['allowed_categories']=self.plan.get('allowed_categories',[])
        self._top_up()
        self._fill()
        self._watchdog()
        self._write_progress()
        self._save_state()
        return self.state["last_progress"] != before

    def _maybe_reload_plan(self):
        """运行中也能吃到外部补充的字段（2026-11-26「回测不能停」）。

        背景：worker 启动时把 plan.json 读进内存，之后再不重读。
        merge_plan.py / add_fields 在运行中补进来的字段它看不见 —— 实测补了 530 个字段后
        progress.plan_fields 还停在 2082，等于白补。
        每 RELOAD_PLAN_EVERY 秒比对一次文件，字段变多就整个换掉（只增不减，cursor 不受影响）。
        """
        now = self.clock()
        if now - self._plan_checked < RELOAD_PLAN_EVERY:
            return
        self._plan_checked = now
        try:
            path = self.run_dir / "plan.json"
            if not path.exists():
                return
            mtime = path.stat().st_mtime
            if mtime == self._plan_mtime:
                return
            self._plan_mtime = mtime
            fresh = read_json(path, {}) or {}
            new_fields = fresh.get("fields") or []
            old_n = len(self.plan.get("fields") or [])
            if len(new_fields) > old_n:
                self.plan["fields"] = new_fields
                for key in ("dataset_fields", "band", "theme_weight", "settings"):
                    if key in fresh:
                        self.plan[key] = fresh[key]
                self._pair_pool.clear()          # 字段池变了，配对缓存要重建
                self._event("plan_grown", before=old_n, after=len(new_fields))
                self.dirty = True
        except Exception as error:  # noqa: BLE001  读不到就下一轮再试，不打断跑批
            self._event("plan_reload_failed", detail=f"{type(error).__name__}: {error}"[:160])

    def run(self, max_steps=None):
        self._event("start", slots=self.slots, cursor=self.state["cursor"],
                    plan=len(self.plan["fields"]))
        steps = 0
        idle_rounds = 0
        try:
            while True:
                # 2026-11-26「回测不能停」：没活干时原地待命，不退出进程。
                # 每 IDLE_POLL 秒重读一次 plan.json（add_fields / merge_plan 写入后即刻生效），
                # 13:00 额度刷新也会自然恢复跑批。
                if self.finished():
                    idle_rounds += 1
                    if idle_rounds == 1:
                        self._event("idle", cursor=self.state["cursor"],
                                    plan=len(self.plan["fields"]),
                                    free_cursor=self.state.get("free_cursor", 0),
                                    free_total=len(self.free_queue))
                    self._save_state(force=True)
                    self._write_progress()
                    self._reload_plan()          # 有新字段/新额度就继续
                    if not self.finished():
                        idle_rounds = 0
                        self._event("resume", cursor=self.state["cursor"],
                                    plan=len(self.plan["fields"]))
                        continue
                    self.sleep(IDLE_POLL)
                    continue
                idle_rounds = 0
                steps += 1
                try:
                    moved = self.step()
                except KeyboardInterrupt:
                    raise
                except Exception as error:  # noqa: BLE001  单次异常不让守护退出
                    self._event("error", detail=f"{type(error).__name__}: {error}"[:300])
                    self._save_state(force=True)
                    self.sleep(30)
                    moved = False
                if max_steps and steps >= max_steps:
                    break
                self.sleep(1 if moved else POLL_SECONDS)
        finally:
            self._save_state(force=True)
            self._write_progress()
        return 0

    def _reload_plan(self):
        """待命时重读 plan.json 与免费清单 —— 让外部注入的字段/新额度即刻生效。"""
        try:
            fresh = read_json(self.run_dir / "plan.json")
            if fresh and fresh.get("fields"):
                if len(fresh["fields"]) != len(self.plan.get("fields") or []):
                    self._event("plan_reloaded", before=len(self.plan.get("fields") or []),
                                after=len(fresh["fields"]))
                self.plan = fresh
                self.settings = fresh.get("settings") or self.settings
            self._load_free_list()
        except Exception as error:  # noqa: BLE001  读不到就下一轮再试，不退出
            self._event("reload_failed", detail=f"{type(error).__name__}: {error}"[:200])


# ── 接班：先收旧机器的在途回执 ─────────────────────────────────────────
def adopt_legacy(client, log=print, idle_timeout=1800, beat=lambda: None):
    import machine_runner as runner
    pending = []
    for path in sorted((ROOT / "30_runs").glob("wave_am_*/receipt.json")):
        phase = (read_json(path, {}) or {}).get("phase")
        if phase == "sending":
            log(f"⚠ 旧回执投递状态未知，需人工按表达式核对 BRAIN 历史：{path.parent.name}")
        elif phase == "poll":
            pending.append(path)
    for path in pending:
        spec = read_json(path.parent / "spec.json")
        start = time.monotonic()
        while time.monotonic() - start < idle_timeout:
            beat()
            try:
                state, detail = runner.step(client, path.parent, spec, slots=0)
            except Exception as error:  # noqa: BLE001
                state, detail = "retry", type(error).__name__
            log(f"  收旧回执 {path.parent.name}: {state} {detail}")
            if state in ("progress", "done"):
                break
            time.sleep(15)
    return len(pending)


# ── 建计划（只读本地，不触网）────────────────────────────────────────────
def screened_fields(runs):
    done = set()
    for directory in runs.glob("wave_am_*_first"):
        spec = read_json(directory / "spec.json", {}) or {}
        results = {r.get("tag"): r for r in read_jsonl(directory / "results.jsonl")
                   if r.get("status") in ("OK", "REUSED")}
        groups = defaultdict(list)
        for case in spec.get("cases", []):
            groups[case["fields"][0]].append(case["tag"])
        done.update(f for f, tags in groups.items() if tags and all(t in results for t in tags))
    return done


def history_arm_priors(runs):
    """从 Alpha Machine 的分组/门控层统计：变体比对照 fitness 高 ≥0.05 且换手 ≤70% 记成功。"""
    priors = defaultdict(lambda: [0, 0])
    gates = set(P.GATES)
    for stage in ("group", "timing"):
        for directory in runs.glob(f"wave_am_*_{stage}"):
            jobs = {j["job"]: j for j in read_jsonl(directory / "jobs.jsonl")}
            res = {r["job"]: r for r in read_jsonl(directory / "results.jsonl")
                   if P.num(r.get("fitness")) is not None}
            controls, variants = {}, []
            for jid, job in jobs.items():
                case, row = job.get("case") or {}, res.get(jid)
                if not row:
                    continue
                (controls.__setitem__(case.get("parent_alpha"), row) if case.get("control")
                 else variants.append((case, row)))
            for case, row in variants:
                base = controls.get(case.get("parent_alpha"))
                if not base or abs(P.num(row.get("sharpe")) or 0) > P.ANOMALY_SHARPE:
                    continue
                if stage == "group":
                    arm = f"group|{case.get('group_operator')}|{case.get('grouping')}"
                    if arm not in P.GROUP_ARMS:
                        continue
                else:
                    exit_ = str(case.get("exit_condition") or "").replace(" ", "")
                    if case.get("entry_condition") not in gates or exit_ not in ("-1", "abs(returns)>0.1"):
                        continue
                    arm = f"gate|{case['entry_condition']}" + ("" if exit_ == "-1" else "|stop")
                ok = (row["fitness"] - base["fitness"] >= 0.05
                      and (P.num(row.get("turnover")) or 1) <= P.TVR_MAX)
                priors[arm][0] += 1
                priors[arm][1] += int(ok)
    return dict(priors)


def free_fields(root, excluded):
    """蓝海池（alphas=0 的免费字段）—— 按「蓝海 + 上新 + 库命中率」排序，并剔除撞车。

    2026-11-26 改造：原来的排序只有 created DESC + sec_cov DESC，不知道撞车 ——
    于是会把 PC 已经撞死的库（dl_riskfree_returns PC 0.917、intraday_pv_feats 0.892）
    和已经跑穿的字段（traversed best_sharpe<0.5）一起排进去。现在三层都排掉：
      ① PC 撞死库（foundation/pc_blacklist.txt）
      ② 库级黑名单（foundation/dataset_blacklist.txt，NO_SEED>=80% 且零产出）
      ③ 字段级判死（traversed_index.tsv best_sharpe<0.5）
    排序用 field_priority：users=0 的蓝海优先、最近上新加分、库历史命中率加权。
    最后按「库内最高分」轮转，避免一个大库独占队列。
    """
    catalog = root / "foundation" / "field_meta.sqlite"
    banned = pc_blacklist(root) | dataset_blacklist(root)
    dead = traversed_dead_fields(root)
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("""
            SELECT dataset, field, type, alphas, created, users FROM field_meta
             WHERE region='USA' AND type IN ('MATRIX','VECTOR') AND sec_cov>=0.9 AND alphas=0
               AND dataset IS NOT NULL AND lower(coalesce(category,''))!='model'
            """).fetchall()
    hit = dataset_hit_rates(root / "30_runs")
    today = datetime.now().date()
    cand = []
    for ds, field, ftype, alphas, created, users in rows:
        if field in excluded or field in dead or ds in banned:
            continue
        cand.append({"dataset": ds, "field": field, "type": ftype, "alphas": alphas,
                     "created": created, "users": users, "source": "free_pool",
                     "score": field_priority({"dataset": ds, "field": field, "alphas": alphas,
                                              "created": created}, hit.get(ds, 0.0), users, today)})
    cand.sort(key=lambda x: (-x["score"], x["dataset"], x["field"]))
    by_ds = defaultdict(list)
    for item in cand:
        by_ds[item["dataset"]].append(item)
    order = sorted(by_ds, key=lambda d: -by_ds[d][0]["score"])   # 每轮从分最高的库取
    out = []
    while by_ds:
        for ds in order:
            if ds not in by_ds:
                continue
            out.append(by_ds[ds].pop(0))
            if not by_ds[ds]:
                del by_ds[ds]
    return out


def build_plan(name, *, from_plan="usa_d1_priority", free_pool=False, free_every=2,
               allow_model_like=False, band=(0.15, 0.30), theme_weight=0.5, root=ROOT):
    runs = root / "30_runs"
    run_dir = runs / f"smart_{name}"
    if (run_dir / "plan.json").exists():
        raise ValueError(f"{run_dir / 'plan.json'} 已存在：同名续跑，或换 --name 新建")
    used_path = root / "foundation" / "used_fields.txt"
    used = {l.strip() for l in used_path.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")} if used_path.exists() else set()
    screened = screened_fields(runs)
    blacklist = wave.load_blacklist()
    traversed_dead = traversed_dead_fields(root)
    ds_black = dataset_blacklist(root)
    pc_black = pc_blacklist(root)
    excluded = Counter()
    picked, seen = [], set()

    def admit(field):
        key = (field["dataset"], field["field"])
        # 注意：这里**不再有 PC_BLACK**（2026-11-28 用户纠正）。
        # PC 是「这条 alpha 的 PnL vs 全平台所有用户已提交 alpha」的表达式级指标，
        # 同库内价值字段与动量字段的 PC 能差 0.5 以上 —— 用库级中位数封库等于误杀整库。
        # 库级 PC 只能当「先验提示」，真正的判据是每条 alpha 跑完后单独测 PC
        # （tools/pc_snapshot.py 对未提交 alpha 同样能测）。
        reason = ("DUPLICATE" if key in seen else "BLACKLIST" if field["field"] in blacklist
                  else "DATASET_BLACK" if field["dataset"] in ds_black
                  else "USED_FIELD" if field["field"] in used
                  else "TRAVERSED_DEAD" if field["field"] in traversed_dead
                  else "SCREENED" if field["field"] in screened
                  else "MODEL_LIKE" if not allow_model_like and P.MODEL_LIKE.search(field["dataset"])
                  else None)
        if reason:
            excluded[reason] += 1
            return False
        seen.add(key)
        return True

    source = []
    if from_plan:
        src = runs / f"alpha_machine_{from_plan}"
        plan = read_json(src / "plan.json")
        index = (read_json(src / "progress.json", {}) or {}).get("index", 0)
        for i, batch in enumerate(plan["batches"][index:], index + 1):
            for f in batch["fields"]:
                source.append({"dataset": f["dataset"], "field": f["field"], "type": f["type"],
                               "alphas": f.get("alphas"), "created": f.get("created"),
                               "source": f"{from_plan}#{i}"})
    planned = [f for f in source if admit(f)]
    # 排序：蓝海 + 甜点区 + 最近上新 + 库命中率。撞车层已在 admit 里剔除，
    # 这里决定的是「先跑谁」——命中率 37% 的库排 0% 的前面。
    hit_rate = dataset_hit_rates(runs)
    users_map = {}
    with closing(sqlite3.connect((root / "foundation" / "field_meta.sqlite").as_uri() + "?mode=ro",
                                  uri=True)) as db:
        for fname, unum in db.execute("SELECT field, users FROM field_meta WHERE region='USA'"):
            users_map[fname] = unum
    today = datetime.now().date()
    planned.sort(key=lambda f: -field_priority(f, hit_rate.get(f["dataset"], 0.0),
                                               users_map.get(f["field"]), today))
    if free_pool:
        free = [f for f in free_fields(root, used | screened | blacklist) if admit(f)]
        merged, fi = [], iter(free)
        for i, field in enumerate(planned, 1):
            merged.append(field)
            if free_every and i % free_every == 0:
                nxt = next(fi, None)
                if nxt:
                    merged.append(nxt)
        merged += list(fi)
        planned = merged
    plan_datasets = {f["dataset"] for f in planned}
    dataset_fields = defaultdict(list)
    catalog = root / "foundation" / "field_meta.sqlite"
    with closing(sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True)) as db:
        for ds, field, ftype, alphas, users in db.execute(
                "SELECT dataset, field, type, alphas, users FROM field_meta WHERE region='USA' "
                "AND type IN ('MATRIX','VECTOR') AND sec_cov>=0.9"):
            if ds in plan_datasets and field not in blacklist:
                dataset_fields[ds].append({"dataset": ds, "field": field, "type": ftype,
                                           "alphas": alphas, "users": users})
    plan = {"name": name, "created": iso(), "from_plan": from_plan, "free_pool": free_pool,
            "dataset_fields": dict(dataset_fields),
            "allow_model_like": allow_model_like, "band": list(band), "theme_weight": theme_weight,
            "settings": dict(BASE), "fields": planned, "excluded": dict(excluded),
            "traversed_dead": len(traversed_dead),
            "arm_priors": history_arm_priors(runs)}
    save_json(run_dir / "plan.json", plan)
    _write_card(root, name, plan)
    return plan


def _write_card(root, name, plan):
    tag = f"sm_{name}"
    datasets = Counter(f["dataset"] for f in plan["fields"])
    card = root / "10_research" / f"{tag}.md"
    if not card.exists():
        card.write_text(f"""---
batch: {tag}
created: {plan['created'][:10]}
---

## 机制
同一字段的截面水平、变化、相对位置和稳定性可能携带不同信号（一阶 5 形态）。
入围后一次只加一个自由度：FULL 确认 → PC 读数（只读）→ decay/中性化/窗口（PC 高时加算子/语义/结构杠杆）
→ 分组 → 门控 → 终审；终审只差相关性 ⇒ 加腿一次（同数据集）。

## 否定条件
- 一阶 5 形态均未达 |Sharpe|≥1.2 且 |Fitness|≥0.6：本字段在本形态集合内无种子（只覆盖已测形态）。
- FULL 确认 Sharpe<1.0：QUICK 伪影。
- 一阶/确认阶段的 PC 不作否定条件：一阶只找信号，后续分组、换形、加腿可能改变 PC。
- 终审（含一次加腿）仍只差相关性：记 NEAR 交 WorkBuddy 定向调优；其它硬项失败：本字段在已测形态内结案。

## 依据
| 来源 | 事实 | 适用范围 | 对本批的动作 |
|---|---|---|---|
| lessons.md §10.1 | USA analyst_consensus 1,824 条仅 1 条过 PC | USA/TOP3000/D1 | FULL 确认后即读 PC（不占槽），只读不淘汰，终审当硬门 |
| WorkBuddy us450 | 同族零占用兄弟字段 _4→_2：PC 0.7559→0.6000 | USA/TOP3000/D1 operating_cashflow_stability | PC>0.70 时先换兄弟字段 |
| WorkBuddy us454/us455 + R20261123_003 | SUBINDUSTRY→STATISTICAL 0.8276→0.7388；细分组→0.7147；同族多腿/换宇宙/decay/择时门压不破 0.7145 | USA/TOP3000/D1 dl_riskfree label 族 | 中性化只试 STATISTICAL；不做同族加腿、不靠 decay 调 PC |
| WorkBuddy us449 | CROWDING 中性化 PC 0.72→0.93 | 同上 operating_cashflow | 删除 CROWDING 变体 |
| WorkBuddy us453 | 不同维度字段相加 PC 0.65~0.69 PASS，Sharpe 摊薄到 ~2.0；ts_decay_linear 平滑 PC 升到 0.74 | 同上 | 终审只差相关性时加一次不同词干的腿 |
| 用户 2026-11-23 | 一阶只为找信号，加腿等调整可能把 PC 调过 | 本计划 | 不按一阶 PC 筛字段或封数据集 |
| lessons.md §11 | QUICK 与 FULL Sharpe 差 −0.20~+0.31 | USA | 种子必须 FULL 确认后才进入后续阶段 |
| wave_am_*_group/timing 历史 | group_rank 全部分支平均降 fitness；多数门控 −0.4~−2.0 | USA/TOP3000/D1，refine+priority | 分支按历史命中率 UCB 只取 4/3 个 |
| 官方 machine_lib / PPT p.11 | turnover→decay 阶梯 | 全地区 | 换手超带时用阶梯取 decay |
| AI打工人 _outcome_2026-09-28 | 唯一过 PC 的条 margin 183bp、换手 11.5% | USA | 排序计入 margin；15–30% 换手只作软偏好 |

## 覆盖计划
字段分母：{len(plan['fields'])}（来源 {plan['from_plan']}{' + 免费池' if plan['free_pool'] else ''}）；
排除：{plan['excluded']}。数据集 {len(datasets)} 个，前五：{datasets.most_common(5)}。
设置：USA / {plan['settings']['universe']} / D1 / decay {plan['settings']['decay']} / {plan['settings']['neutralization']}。
""", encoding="utf-8")
    spec = root / "20_batches" / f"{tag}.json"
    if not spec.exists():
        save_json(spec, {"tag": tag, "research_id": tag, "region": "USA", "delay": 1,
                         "universe": plan["settings"]["universe"], "theme": "smart_machine",
                         "settings": plan["settings"], "fields": len(plan["fields"]),
                         "plan": f"30_runs/smart_{name}/plan.json"})


def print_status(name):
    run_dir = ROOT / "30_runs" / f"smart_{name}"
    progress = read_json(run_dir / "progress.json")
    if not progress:
        print("还没有进度文件。")
        return 1
    print(json.dumps(progress, ensure_ascii=False, indent=1))
    ready = read_jsonl(run_dir / "candidates.jsonl")
    near = read_jsonl(run_dir / "handoff_seeds.jsonl")
    print(f"全项通过 {len(ready)} 条；近失种子 {len(near)} 条 → {run_dir / 'candidates.md'}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--name", default="usa_d1_smart")
    ap.add_argument("--build", action="store_true", help="只建计划并预览（不触网）")
    ap.add_argument("--run", action="store_true", help="正式回测")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--from-plan", default="usa_d1_priority",
                    help="沿用该 Alpha Machine 计划在 progress.json 位置之后的字段顺序")
    ap.add_argument("--free-pool", action="store_true", help="穿插 alphas=0 免费字段")
    ap.add_argument("--free-every", type=int, default=2, help="每 N 个计划字段插 1 个免费字段")
    ap.add_argument("--allow-model-like", action="store_true", help="不排除名称像 model 的数据集")
    ap.add_argument("--band", default="0.15,0.30", help="换手软目标带")
    ap.add_argument("--theme-weight", type=float, default=0.5, help="出带惩罚权重，0=不管换手带")
    ap.add_argument("--slots", type=int, default=6, choices=range(1, 9))
    ap.add_argument("--daily-cap", type=int, default=4800,
                    help="每日投递上限（按全部模拟条数算；用户 2026-11-24：主回测器 4800，留 200 给 WorkBuddy）")
    ap.add_argument("--max-open", type=int, default=None, help="同时推进的字段家族数（默认按 槽位×批量 自动）")
    ap.add_argument("--batch", type=int, default=10, choices=range(1, MAX_BATCH + 1),
                    help="每次批量模拟几条（平台按次算槽，一批只占 1 槽；默认 10 = 平台上限，课程口径）")
    ap.add_argument("--no-adopt", action="store_true", help="不先收旧机器在途回执")
    ap.add_argument("--secondary", action="store_true",
                    help="第二个计划（例如 ASI Power Pool），只占 .smart_<name>.lock，跟 USA 主线并行；"
                         "plan.json 里 profile 不是 regular 时自动按第二个计划处理")
    ap.add_argument("--sc-mode", default="auto", choices=("auto", "platform", "shadow", "local"),
                    help="终审 SC：auto=本地 SC 验证通过前只做影子对比，通过后改用本地（见 tools/local_corr.py）")
    a = ap.parse_args(argv)
    if a.status:
        return print_status(a.name)
    run_dir = ROOT / "30_runs" / f"smart_{a.name}"
    band = tuple(float(x) for x in a.band.split(","))
    if not (run_dir / "plan.json").exists():
        plan = build_plan(a.name, from_plan=a.from_plan, free_pool=a.free_pool,
                          free_every=a.free_every, allow_model_like=a.allow_model_like,
                          band=band, theme_weight=a.theme_weight)
        print(f"计划已建：{len(plan['fields'])} 个字段，排除 {plan['excluded']}")
        print(f"分支先验 {len(plan['arm_priors'])} 个；研究卡 10_research/sm_{a.name}.md")
    plan = read_json(run_dir / "plan.json")
    for f in plan["fields"][:8]:
        print(f"  {f.get('source') or '-':<24} {f['dataset']:<24} {f['field']} (alphas={f.get('alphas')})")
    if not a.run:
        return 0
    if a.slots > 6:
        print(f"⚠ {a.slots} 槽会挤占 WorkBuddy 的 2 槽（两路合计上限 8）")
    secondary = a.secondary or (plan.get("profile") or "regular") != "regular"
    names = ((f".smart_{a.name}.lock",) if secondary else
             (".overnight_machine.lock", ".alpha_machine.lock", ".smart_machine.lock"))
    locks = [wave.EngineLock(ROOT / "30_runs" / n) for n in names]
    held = []
    for lock in locks:
        error = lock.acquire()
        if error:
            for h in held:
                h.release()
            raise SystemExit(f"只开一个主脚本：{lock.path.name} 被占用（{error}）。先停掉旧主脚本再启动。")
        held.append(lock)
    try:
        client = wave.BrainClient()
        client.login()
        if not a.no_adopt and not secondary:
            n = adopt_legacy(client, beat=lambda: [h.heartbeat() for h in held])
            print(f"旧在途回执 {n} 组已处理")
        machine = SmartMachine(a.name, client, slots=a.slots, daily_cap=a.daily_cap,
                               max_open=a.max_open, locks=held, sc_mode=a.sc_mode, batch=a.batch)
        return machine.run()
    finally:
        for lock in held:
            lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
