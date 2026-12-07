# -*- coding: utf-8 -*-
"""Smart Machine 回归测试：用假平台跑通 投递 → 回执 → PC → 分支 → 终审 全链路。

覆盖 2026-11-23 复盘出的每一个故障：
  - 404 回执不再无限等待（先查历史对账，查不到记 UNVERIFIED）
  - 丢回执的字段记 INCOMPLETE（待补），不下 NO_SEED 负面结论
  - PC 首读只给 Retry-After / 空 body 时继续轮询，不当成失败
  - 一阶/确认阶段 PC 只读不淘汰；PC>0.70 只上实测有效的杠杆（兄弟字段、STATISTICAL）
  - 终审只差 PC 时加腿，腿必须是不同词干的字段（同族腿 us454/us455 实测无效）
  - |Sharpe|>5 伪影隔离并写黑名单建议
  - 429 时降并发；任何时刻在途 ≤ slots；同一作业键不重复投递
  - 进程中断后从磁盘恢复在途回执继续收
  - AI 节点：简报的语义分族覆盖词干、追加一阶形态；指令 skip/inject/pause/resume；
    lever_result 按数据集降低低收益调法的试验频率
"""
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import smart_machine as sm  # noqa: E402
import smart_policy as P  # noqa: E402
from stage1 import BASE  # noqa: E402


def resp(code, data=None, headers=None, text=None):
    body = text if text is not None else ("" if data is None else json.dumps(data))
    return SimpleNamespace(status_code=code, headers=headers or {}, text=body,
                           json=(lambda: data) if data is not None else (lambda: (_ for _ in ()).throw(ValueError())))


class Clock:
    def __init__(self):
        self.t = 1_795_400_000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def oracle(expr, settings):
    full = settings.get("simulationMode") == "FULL"
    if "art_field" in expr:
        return 9.5, 12.0, 0.5, 0.01
    if "weakfull_field" in expr or "softseed_field" in expr:   # QUICK 好看，FULL 变弱，调优（分组）后才过线
        strong = "weakfull_field" in expr
        if expr.startswith("group_zscore("):
            return 2.0, 1.3, 0.22, 0.0015
        if expr.startswith(("rank(", "-(rank(", "group_rank(", "-(group_rank(")):
            if not full:
                return (1.5, 0.9, 0.25, 0.0008) if strong else (1.3, 0.65, 0.25, 0.0008)
            return 1.1, 0.45, 0.24, 0.0009
        return 0.6, 0.2, 0.3, 0.0002
    if "good_field" in expr or "pc_field" in expr:
        # group_rank(...,country)：2026-11-26 起 Power Pool 一阶的截面形态换成国家内排名
        if expr.startswith(("rank(", "-(rank(", "group_rank(", "-(group_rank(")):
            return (1.8, 1.1, 0.24, 0.0012) if full else (1.5, 0.8, 0.25, 0.0008)
        if expr.startswith("group_zscore("):
            return 2.0, 1.3, 0.22, 0.0015
        return 0.6, 0.2, 0.3, 0.0002
    return 0.3, 0.1, 0.4, 0.0001


class FakeBrain:
    def __init__(self, clock, lose=(), history=True, pc=None):
        self.clock, self.lose, self.history = clock, set(lose), history
        self.sims, self.alphas, self.n, self.limit = {}, {}, 0, 6
        self.pc_polls, self.max_running, self.posts = {}, 0, 0
        self.pc = pc or (lambda code: 0.86 if "pc_field" in code else 0.62)

    def login(self):
        pass

    def running(self):
        return sum(1 for s in self.sims.values() if s["ticks"] > 0)

    def _alpha(self, aid, body):
        sh, fit, tvr, margin = oracle(body["regular"], body["settings"])
        self.alphas[aid] = {"id": aid, "type": "REGULAR", "regular": {"code": body["regular"]},
                            "settings": body["settings"], "dateCreated": "2026-11-23T14:00:00+08:00",
                            "is": {"sharpe": sh, "fitness": fit, "turnover": tvr, "margin": margin,
                                   "longCount": 1500, "shortCount": 1500,
                                   "checks": [{"name": n, "result": "PASS"} for n in
                                              ("LOW_SHARPE", "LOW_FITNESS", "LOW_TURNOVER", "HIGH_TURNOVER",
                                               "CONCENTRATED_WEIGHT", "LOW_SUB_UNIVERSE_SHARPE", "LOW_2Y_SHARPE")]
                                             + [{"name": "DATA_DIVERSITY", "result": "PENDING"}]}}

    def _request(self, method, url, **kw):
        parsed = urlparse(url)
        path = parsed.path
        if method == "POST":
            assert isinstance(kw["json"], dict), "单条模拟必须直接提交 dict"
            if self.running() >= self.limit:
                return resp(429, {"detail": "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"})
            self.n += 1
            self.posts += 1
            self.sims[f"S{self.n}"] = {"body": kw["json"], "ticks": 3}
            self.max_running = max(self.max_running, self.running())
            return resp(201, headers={"Location": f"{sm.API}/simulations/S{self.n}"}, text="")
        if m := re.match(r"^/simulations/(S\d+)$", path):
            sid = m.group(1)
            if sid in self.lose:
                return resp(404, {"detail": "Not found"})
            sim = self.sims[sid]
            if sim["ticks"] > 0:
                sim["ticks"] -= 1
                return resp(200, {"progress": 0.5}, {"Retry-After": "5"})
            # 🔴 2026-11-28：原来生成 "A7" 这种 2~4 位 id，而平台的 alpha id 是 8 位。
            # 这个假 id 会一路流进 workbuddy_queue（wb_queue 的 ALPHA 正则是 8 位，会拒绝），
            # 历史上队列里出现过的 "A2x0" 就是这么来的。测试也要用合法 id，否则
            # 测「自动交接」时会因为 id 校验失败而永远看不到那一行。
            aid = f"A{sid[1:]:0>7}"
            if aid not in self.alphas:
                self._alpha(aid, sim["body"])
            return resp(200, {"status": "COMPLETE", "alpha": aid})
        if m := re.match(r"^/alphas/(\w+)/correlations/prod$", path):
            k = self.pc_polls.get(m.group(1), 0)
            self.pc_polls[m.group(1)] = k + 1
            if k == 0:
                return resp(202, headers={"Retry-After": "1"}, text="")
            if k == 1:
                return resp(200, text="")
            return resp(200, {"max": self.pc(self.alphas[m.group(1)]["regular"]["code"])})
        if re.match(r"^/alphas/\w+/correlations/self$", path):
            return resp(200, {"max": 0.41})
        if m := re.match(r"^/alphas/(\w+)/recordsets/yearly-stats$", path):
            # 逐年 Sharpe 跟随该 alpha 自己的 Sharpe：一阶救援通道会读它，
            # 若固定返回 1.2/0.9，所有字段都会被「救」，老用例就失去意义。
            sh = (self.alphas.get(m.group(1)) or {}).get("is", {}).get("sharpe", 0.0)
            return resp(200, {"schema": {"properties": [{"name": "year"}, {"name": "sharpe"}]},
                              "records": [["2022", sh], ["2023", sh]]})
        if m := re.match(r"^/alphas/(\w+)$", path):
            return resp(200, self.alphas[m.group(1)])
        if path.startswith("/users/self/alphas"):
            if self.history:
                for sid in self.lose:
                    if sid in self.sims and f"H{sid[1:]}" not in self.alphas:
                        self._alpha(f"H{sid[1:]}", self.sims[sid]["body"])
            rows = [a for a in self.alphas.values() if self.history or a["id"].startswith("A")]
            return resp(200, {"results": rows})
        return resp(404, {"detail": path})


def build(tmp_path, name, fields, monkeypatch, dataset_fields=None, mode=None):
    """造一个计划。

    mode：显式指定 simulationMode。2026-11-26 起 stage1.BASE 默认 FULL（QUICK 下 maxTrade
    不生效），所以不传就是 FULL。少数测试专门覆盖「一阶 QUICK → 二阶段 CONFIRM FULL」这条
    老路径，要显式传 mode="QUICK" —— 它已不在生产使用，只作回归保护。
    """
    monkeypatch.setattr(sm.wave, "load_blacklist", lambda: {"bl_field"})
    settings = dict(BASE)
    if mode:
        settings["simulationMode"] = mode
    plan = {"name": name, "settings": settings, "band": [0.15, 0.30], "theme_weight": 0.5,
            "fields": [{"dataset": d, "field": f, "type": "MATRIX", "alphas": a, "source": "t"}
                       for d, f, a in fields],
            "arm_priors": {k: [36, 14 if "rank(cap)" in k else 2] for k in P.GROUP_ARMS},
            "dataset_fields": dataset_fields or {}}
    sm.save_json(tmp_path / "30_runs" / f"smart_{name}" / "plan.json", plan)


def drive(machine, clock, steps=3000, crash_at=None, factory=None):
    for i in range(steps):
        if machine.finished():
            break
        if crash_at is not None and i == crash_at:
            machine._save_state(force=True)
            machine = factory()
        machine.step()
        clock.sleep(4)
    return machine


def write_ai(tmp_path, name, briefs=None, directives=None):
    ai = tmp_path / "30_runs" / f"smart_{name}" / "ai"
    (ai / "briefs").mkdir(parents=True, exist_ok=True)
    for ds, brief in (briefs or {}).items():
        (ai / "briefs" / f"{ds}.json").write_text(json.dumps(brief), encoding="utf-8")
    if directives:
        (ai / "directives.jsonl").write_text("\n".join(map(json.dumps, directives)) + "\n", encoding="utf-8")
    return ai


def machine_for(tmp_path, name, brain, clock):
    return sm.SmartMachine(name, brain, root=tmp_path, slots=6, clock=clock, sleep=clock.sleep,
                           log=lambda *_: None, reuse_index={})


FIELDS = [("dsA", "good_field", 0), ("dsB", "pc_field", 5), ("dsC", "dead_field", 12),
          ("dsD", "art_field", 3), ("dsE", "bl_field", 1)]


def test_full_pipeline_verdicts_and_slot_cap(tmp_path, monkeypatch):
    build(tmp_path, "t", FIELDS, monkeypatch)
    clock = Clock()
    brain = FakeBrain(clock, lose={"S3"})
    m = drive(machine_for(tmp_path, "t", brain, clock), clock)
    verdicts = {c["field"]: c["verdict"] for c in m.state["closed"].values()}
    assert verdicts == {"good_field": "READY", "pc_field": "NEAR",
                        "dead_field": "NO_SEED", "art_field": "ANOMALY"}
    assert m.state["skipped"] == {"BLACKLIST": 1}
    assert brain.max_running <= 6
    keys = [j["jobkey"] for j in m.jobs.values()]
    assert len(keys) == len(set(keys))
    assert "art_field" in (m.run_dir / "blacklist_suggestions.txt").read_text(encoding="utf-8")
    ready = sm.read_jsonl(m.run_dir / "candidates.jsonl")
    assert ready and all(c["verdict"]["pc"] <= 0.70 for c in ready)


def test_lost_receipt_marks_incomplete_and_survives_restart(tmp_path, monkeypatch):
    build(tmp_path, "r", [("dsA", "good_field", 0), ("dsC", "dead_field", 12)], monkeypatch)
    clock = Clock()
    brain = FakeBrain(clock, lose={"S2"}, history=False)
    factory = lambda: machine_for(tmp_path, "r", brain, clock)  # noqa: E731
    m = drive(factory(), clock, crash_at=12, factory=factory)
    good = next(c for c in m.state["closed"].values() if c["field"] == "good_field")
    assert good["verdict"] == "INCOMPLETE"
    statuses = [r["status"] for r in m.results.values()]
    assert statuses.count("UNVERIFIED") == 1
    assert m.finished()


DSB = {"dsB": [{"dataset": "dsB", "field": "pc_field", "type": "MATRIX", "alphas": 5, "users": 3},
               {"dataset": "dsB", "field": "pc_field_2", "type": "MATRIX", "alphas": 0, "users": 0},
               {"dataset": "dsB", "field": "other_dim", "type": "MATRIX", "alphas": 1, "users": 1}]}


def test_high_pc_is_not_a_filter_and_sibling_field_fixes_it(tmp_path, monkeypatch):
    # 2026-11-28：生产不再走 QUICK；且 _pc_ready 会把 QUICK 的条挡在 PC 之外，
    # 所以这类「要验证降 PC 杠杆」的测试必须用 FULL。
    build(tmp_path, "s", [("dsB", "pc_field", 5)], monkeypatch, DSB, mode="FULL")
    clock = Clock()
    brain = FakeBrain(clock, pc=lambda code: 0.60 if "pc_field_2" in code else 0.75)
    m = drive(machine_for(tmp_path, "s", brain, clock), clock)
    family = sm.read_jsonl(m.run_dir / "families.jsonl")[0]
    assert family["verdict"] == "READY" and family["active_field"] == "pc_field_2"
    effects = sm.read_jsonl(m.run_dir / "pc_effects.jsonl")
    assert any(e["lever"] == "sibling" and e["pc_after"] == 0.60 for e in effects)
    assert "CROWDING" not in {j["settings"].get("neutralization") for j in m.jobs.values()}


def test_leg_uses_a_different_stem_only(tmp_path, monkeypatch):
    build(tmp_path, "l", [("dsB", "pc_field", 5)], monkeypatch, DSB, mode="FULL")
    clock = Clock()
    brain = FakeBrain(clock, pc=lambda code: 0.66 if ("other_dim" in code and "pc_field" in code) else 0.78)
    m = drive(machine_for(tmp_path, "l", brain, clock), clock)
    family = sm.read_jsonl(m.run_dir / "families.jsonl")[0]
    assert family["legged"] is True and family["verdict"] == "READY"
    leg_fields = {f for j in m.jobs.values() if j["stage"] == "LEG" for f in j["case"]["fields"]}
    assert leg_fields == {"pc_field", "other_dim"}          # 同词干的 pc_field_2 不能当腿


def test_pc_cooldown_backoff_survives_retry():
    """🔴 2026-11-28：冷却重试不能把 rounds 弄丢。

    _retry_cooled_pc 第一版在重排前 pop 掉冷却条目，而 _pc_blank 靠读 rounds 来加倍
    冷却时长 —— pop 之后每次都从第 1 轮开始，永远停在 30 分钟，指数退避形同虚设。
    这条测试锁死：重试后 rounds 保留、until 往后推。
    """
    import types
    from pathlib import Path
    now = [1000.0]
    m = SimpleNamespace(
        clock=lambda: now[0],
        state={"checks": {"pc:AAAAAAAA": {"done": True, "value": None, "blank": 6,
                                         "tries": 3, "created": 0, "next_at": 0}},
               "pc_cooldown": {"AAAAAAAA": {"until": 500.0, "rounds": 2}}},
        dirty=False,
        _event=lambda *a, **k: None,
        _request_check=lambda kind, alpha, fam: f"{kind}:{alpha}",
    )
    m._retry_cooled_pc = types.MethodType(smart_machine_cooldown()._retry_cooled_pc, m)         if False else None
    # 直接调类方法（避免构造整个 SmartMachine）
    import smart_machine as sm
    sm.SmartMachine._retry_cooled_pc(m)
    cool = m.state["pc_cooldown"]["AAAAAAAA"]
    assert cool["rounds"] == 2, "rounds 必须保留，否则退避永远不升级"
    assert cool["until"] > now[0], "重试后 until 要往后推，避免立刻再被唤醒"
    assert cool["retried"] == 1
    assert m.state["checks"]["pc:AAAAAAAA"]["blank"] == 0     # 空 body 计数要重置


def test_wb_judge_never_claims_success_without_pc():
    """🔴 2026-11-28：PC/SC 读不到时绝不判成功。

    背景：未提交的 alpha 平台恒 PENDING（P21），所以 after.pc 常是 None。
    旧版 judge() 在 pc is None 时直接放行 ⇒ 只要没别的硬项 FAIL 就判 SUCCESS，
    完全没看 PC —— 而 PC 正是 WorkBuddy 最该改善的东西。这条测试锁死这个回归。
    """
    import wb_queue as W
    before = {"sh": 1.74, "fit": 2.03, "pc": 0.94, "fails": ["PROD_CORRELATION"]}
    # after 的 PC 没读到（平台 PENDING）
    blind = {"sh": 1.70, "fit": 1.98, "pc": None, "sc": None, "fails": []}
    assert W.judge(before, blind) == "AWAIT_PC"
    # SC 也没有，同样不判
    assert W.judge(before, {**blind, "pc": 0.60, "sc": None}) == "AWAIT_PC"
    # 两个都读到了，才允许判成功
    ok = {"sh": 1.70, "fit": 1.98, "pc": 0.60, "sc": 0.40, "fails": []}
    assert W.judge(before, ok) == "SUCCESS"
    # PC 读到但超线：不能算成功
    over = {"sh": 1.70, "fit": 1.98, "pc": 0.85, "sc": 0.40, "fails": []}
    assert W.judge(before, over) == "PARTIAL"      # PC 从 0.94 降到 0.85 且 Sharpe 没掉


def test_policy_helpers():
    assert P.parse_outer("-ts_std_dev(winsorize(ts_backfill(f,120),std=4),22)")[1:] == (
        "ts_std_dev", "winsorize(ts_backfill(f,120),std=4)", 22)
    assert P.parse_outer("rank(x)")[1] is None
    assert P.is_free("rank(winsorize(ts_backfill(fx,120),std=4))", "fx", 0)
    assert not P.is_free("group_rank(rank(fx),densify(bucket(rank(cap),range='0.1, 1, 0.1')))", "fx", 0)
    assert P.decay_step(4, 0.55) == 12 and P.decay_step(4, 0.25) == 4
    assert P.stem("quantile_label_3bucket_20day_ohlcv") == P.stem("quantile_label_4bucket_60day_ohlcv")
    assert P.stem("operating_cashflow_stability_factor_4") == "operating_cashflow_stability_factor"
    assert P.MODEL_LIKE.search("dl_riskfree_returns") and not P.MODEL_LIKE.search("analyst15")
    verdict = P.final_verdict({"mode": "FULL", "checks": {}, "margin_bp": 12, "long": 1500,
                               "short": 1400, "turnover": 0.2}, 0.62, 0.41, [[2022, 1.1], [2023, 0.0]])
    assert verdict["status"] == "FAIL" and "TAIL_DEAD" in verdict["fails"]
    assert P.final_verdict({"mode": "FULL", "checks": {}}, None, 0.3, [])["status"] == "PENDING"


def test_brief_semantic_families_override_stems(tmp_path, monkeypatch):
    dsf = {"dsB": [{"dataset": "dsB", "field": "pc_field", "type": "MATRIX", "alphas": 5, "users": 3},
                   {"dataset": "dsB", "field": "other_dim", "type": "MATRIX", "alphas": 1, "users": 1},
                   {"dataset": "dsB", "field": "alt_dim", "type": "MATRIX", "alphas": 1, "users": 1}]}
    build(tmp_path, "b", [("dsB", "pc_field", 5)], monkeypatch, dsf)
    write_ai(tmp_path, "b", briefs={"dsB": {
        "dataset": "dsB", "families": {"revision": ["pc_field", "other_dim"], "liquidity": ["alt_dim"]},
        "shapes": [{"name": "dev60", "template": "{w}/ts_mean({w},60)-1"}]}})
    clock = Clock()
    brain = FakeBrain(clock, pc=lambda code: 0.66 if ("alt_dim" in code and "pc_field" in code) else 0.78)
    m = drive(machine_for(tmp_path, "b", brain, clock), clock)
    first = [j["case"]["mechanism"] for j in m.jobs.values() if j["stage"] == "FIRST"]
    assert "ai_dev60" in first
    leg_fields = {f for j in m.jobs.values() if j["stage"] == "LEG" for f in j["case"]["fields"]}
    assert leg_fields == {"pc_field", "alt_dim"}                 # other_dim 被简报认定为同族
    assert any(j["case"].get("sibling") == "other_dim" for j in m.jobs.values())


def test_directives_skip_inject_pause_and_scoped_lever_evidence(tmp_path, monkeypatch):
    dsf = {"dsA": [{"dataset": "dsA", "field": "good_field", "type": "MATRIX", "alphas": 0}],
           "dsC": [{"dataset": "dsC", "field": "dead_field", "type": "MATRIX", "alphas": 12}],
           "dsD": [{"dataset": "dsD", "field": "good_field3", "type": "MATRIX", "alphas": 1}]}
    build(tmp_path, "d", [("dsA", "good_field", 0), ("dsC", "dead_field", 12)], monkeypatch, dsf)
    ai = write_ai(tmp_path, "d", directives=[
        {"op": "skip_dataset", "dataset": "dsC", "reason": "t"},
        {"op": "inject", "dataset": "dsD", "field": "good_field3",
         "exprs": ["group_zscore(rank(winsorize(ts_backfill(good_field3,120),std=4)),sector)"]},
        {"op": "pause"},
        *[{"op": "lever_result", "lever": "neut_statistical", "dataset": "dsD", "pc_before": 0.8, "pc_after": 0.8}] * 5,
        {"op": "bogus"}])
    clock = Clock()
    brain = FakeBrain(clock)
    m = machine_for(tmp_path, "d", brain, clock)
    for _ in range(30):
        m.step()
        clock.sleep(4)
    assert brain.posts == 0                                      # 暂停时不投递
    with (ai / "directives.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"op": "resume"}) + "\n")
    m = drive(m, clock)
    verdicts = {c["field"]: c["verdict"] for c in m.state["closed"].values()}
    assert verdicts == {"good_field": "READY", "good_field3": "READY"}
    assert m.state["skipped"] == {"AI_SKIP_DATASET": 1}
    assert "neut_statistical" not in m.ctx["disabled"]
    assert m.ai["lever_by_dataset"]["dsD"]["neut_statistical"]["n"] == 5
    assert sm.P.lever_allowed("neut_statistical", {"dataset": "dsA", "field": "good_field"}, m.ctx)
    sampled = [sm.P.lever_allowed("neut_statistical", {"dataset": "dsD", "field": f"field_{i}"}, m.ctx)
               for i in range(100)]
    assert 0 < sum(sampled) < len(sampled)
    m._lever_result("neut_statistical", 0.8, 0.69, "ai", "dsD")
    assert sm.P.lever_allowed("neut_statistical", {"dataset": "dsD", "field": "good_field3"}, m.ctx)
    applied = sm.read_jsonl(ai / "applied.jsonl")
    assert [a["ok"] for a in applied].count(False) == 1
    assert (ai / "requests" / "dsA.json").exists()



# ── 本地 SC（tools/local_corr.py）──────────────────────────────────────
import datetime as _dt  # noqa: E402
import random as _random  # noqa: E402


def _walk(seed, n=1100):
    rnd = _random.Random(sum(ord(c) * (i + 7) for i, c in enumerate(seed)))
    return [rnd.gauss(0, 1) for _ in range(n)]


def _pnl(rets):
    day0, total, rows = _dt.date(2021, 1, 1), 0.0, []
    for i, r in enumerate(rets):
        total += r
        rows.append([(day0 + _dt.timedelta(days=i)).isoformat(), total])
    return {"schema": {"properties": [{"name": "date"}, {"name": "pnl"}]}, "records": rows}


class CorrBrain(FakeBrain):
    """在 FakeBrain 上加：已提交列表（stage=OS）、PnL 端点、平台 SC 计数。"""

    def __init__(self, clock, like=None, broken_pnl=False, **kw):
        super().__init__(clock, **kw)
        self.like, self.broken_pnl, self.sc_calls = like, broken_pnl, 0

    def _request(self, method, url, **kw):
        path = urlparse(url).path
        if path == "/users/self/alphas" and (kw.get("params") or {}).get("stage") == "OS":
            return resp(200, {"results": [
                {"id": "SUB1", "dateSubmitted": "2026-10-01", "settings": {"region": "USA"}},
                {"id": "SUB2", "dateSubmitted": "2026-10-02", "settings": {"region": "USA"}},
                {"id": "SUBE", "dateSubmitted": "2026-10-03", "settings": {"region": "EUR"}}]})
        if m := re.match(r"^/alphas/(\w+)/recordsets/pnl$", path):
            aid = m.group(1)
            if aid.startswith("SUB"):
                return resp(200, _pnl(_walk(aid)))
            if self.broken_pnl:
                return resp(404, {"detail": "no pnl"})
            base, noise = _walk(self.like or aid), _walk(aid + "#")
            return resp(200, _pnl([b + 0.3 * e for b, e in zip(base, noise)]))
        if re.match(r"^/alphas/\w+/correlations/self$", path):
            self.sc_calls += 1
        return super()._request(method, url, **kw)


def corr_machine(tmp_path, name, brain, clock, mode="auto"):
    return sm.SmartMachine(name, brain, root=tmp_path, slots=6, clock=clock, sleep=clock.sleep,
                           log=lambda *_: None, reuse_index={}, sc_mode=mode)


def _checks(m, kind):
    return [c for c in m.state["checks"].values() if c["kind"] == kind]


def test_local_sc_shadow_keeps_platform_decision(tmp_path, monkeypatch):
    build(tmp_path, "sh", [("dsA", "good_field", 0)], monkeypatch)
    clock = Clock()
    brain = CorrBrain(clock)                       # 目标与已提交不相关：本地 ≈ 0，平台 0.41
    m = drive(corr_machine(tmp_path, "sh", brain, clock), clock)
    assert m._sc_mode() == "shadow"
    rows = sm.read_jsonl(m.run_dir / "sc_compare.jsonl")
    assert rows and all(r["platform"] == 0.41 and abs(r["local"]) < 0.2 for r in rows)
    assert all(c["local"]["compared"] == 2 for c in _checks(m, "sc_local"))   # 只比 USA 的 2 条
    family = sm.read_jsonl(m.run_dir / "families.jsonl")[0]
    assert family["verdict"] == "READY"            # 决策仍按平台 SC
    assert not (tmp_path / "30_runs" / "_local_sc_validated.json").exists()


def test_local_sc_mode_uses_local_value_without_platform_queue(tmp_path, monkeypatch):
    build(tmp_path, "lo", [("dsA", "good_field", 0)], monkeypatch)
    sm.save_json(tmp_path / "30_runs" / "_local_sc_validated.json", {"ok": True})
    clock = Clock()
    brain = CorrBrain(clock, like="SUB1")          # 目标几乎就是 SUB1：本地 SC 很高
    m = drive(corr_machine(tmp_path, "lo", brain, clock), clock)
    first = _checks(m, "sc_local")[0]
    assert first["value"] > 0.9 and first["local"]["top"][0][1] == "SUB1"
    family = sm.read_jsonl(m.run_dir / "families.jsonl")[0]
    assert family["verdict"] != "READY"
    assert brain.sc_calls < len(_checks(m, "sc_local"))   # 只有每 5 次的核对才读平台


def test_local_sc_falls_back_to_platform_when_pnl_missing(tmp_path, monkeypatch):
    build(tmp_path, "fb", [("dsA", "good_field", 0)], monkeypatch)
    sm.save_json(tmp_path / "30_runs" / "_local_sc_validated.json", {"ok": True})
    clock = Clock()
    brain = CorrBrain(clock, broken_pnl=True)
    m = drive(corr_machine(tmp_path, "fb", brain, clock), clock)
    assert brain.sc_calls >= 1
    family = sm.read_jsonl(m.run_dir / "families.jsonl")[0]
    assert family["verdict"] == "READY"
    events = sm.read_jsonl(tmp_path / "30_runs" / "_events.jsonl")
    assert any(e["kind"] == "sc_fallback" for e in events)


def test_shadow_comparisons_enable_and_revoke_local_sc(tmp_path, monkeypatch):
    build(tmp_path, "au", [("dsA", "good_field", 0)], monkeypatch)
    clock = Clock()
    m = corr_machine(tmp_path, "au", CorrBrain(clock), clock)
    def pair(aid, plat, loc):
        for kind, v in (("sc", plat), ("sc_local", loc)):
            m.state["checks"][f"{kind}:{aid}"] = {"kind": kind, "alpha": aid, "family": "f0", "done": True,
                                                  "value": v, "tries": 1, "created": 0, "next_at": 0}
        m._sc_followup(m.state["checks"][f"sc_local:{aid}"])
    for i in range(4):
        pair(f"X{i}", 0.40, 0.41)
    assert m._sc_mode() == "shadow"                # 不到 5 条不开
    pair("X4", 0.52, 0.50)
    assert m._sc_mode() == "local"
    pair("X5", 0.30, 0.45)                         # 差 0.15 ⇒ 立刻撤销
    assert m._sc_mode() == "shadow"


# ── 近两年救援通道（2026-11-24）─────────────────────────────────────────
# 一阶只比全期 Sharpe，实测与「近两年还活着」的秩相关是 −0.13（33 族），
# 导致全期被 2014-2018 拉低、近期很强的字段被直接判 NO_SEED。
# 这里锁死新通道的行为，避免以后改动把救援开成「人人都救」。

def _first_row(field, sharpe, fitness, yearly):
    return {"job": "j1", "expr": f"rank(winsorize(ts_backfill({field},120),std=4))",
            "settings": {"simulationMode": "QUICK"}, "mechanism": "cross_section",
            "stage": "FIRST", "control": False, "arm": None, "sibling": None,
            "yearly": yearly, "status": "OK", "alpha": "A" + field[:3],
            "sharpe": sharpe, "fitness": fitness, "turnover": 0.02,
            "margin_bp": 40.0, "long": 1500, "short": 1500}


def _family(field="fld", dataset="ds1"):
    return {"id": "f1", "field": field, "dataset": dataset, "stage": "FIRST", "status": "ACTIVE"}


def test_recent_parses_only_last_two_years():
    assert P._recent([[2014, 4.7], [2022, 1.2], [2023, 0.8]]) == (1.0, 0.8, 1.2)
    assert P._recent([[2023, 1.0]]) is None                  # 不足两年
    assert P._recent(None) is None
    assert P._recent([[2022, None], [2023, 1.0]]) is None    # 有效点不足两年


def test_strong_recent_rescues_weak_full_period_field():
    """全期 0.54 / 近两年 1.25 —— 正是 retained_earnings_3 的真实形状。"""
    fam = _family()
    ctx = {}
    row = _first_row("retained_earnings_3", 0.54, 0.36, [[2021, 1.25], [2022, 1.97], [2023, 0.54]])
    decision = P.decide(fam, [row], ctx)
    assert decision["next"] == "CONFIRM"                      # 被救回来
    assert fam["seed_sign"] == 1
    assert "近两年" in fam["rescue"]
    assert ctx["recent_rescues"] == 1


def test_negative_recent_flips_the_sign():
    fam = _family()
    row = _first_row("fld", -0.5, -0.2, [[2022, -1.5], [2023, -0.9]])
    decision = P.decide(fam, [row], {})
    assert decision["next"] == "CONFIRM" and fam["seed_sign"] == -1


def test_first_is_full_flips_negative_signal_instead_of_discarding_it():
    """一阶就上 FULL 时，负 Sharpe 的强信号必须被 reverse() 收下，不能判 QUICK_ARTIFACT。

    真实形状（risk60 · rsk60_last，2026-11-28）：level 模板 sh -1.85 / fit -2.76 / margin -106.7bp，
    兄弟行最好 +0.57。修前：家族落 QUICK_ARTIFACT「FULL 确认最好 Sharpe 0.57」，
    反向后本该是 1.85 / 2.76 / 107bp 的可交候选。

    2026-11-28 第二修（Codex 审查 #1）：取反只是改了 expr 和指标，**alpha ID 仍是原式的**
    （原式 PnL 与 reverse() 正好相反）。所以取反行只能当假设，不能进候选池、不能拿去查 PC。
    """
    fam = _family()
    neg = _first_row("fld", -1.85, -2.76, None)
    neg.update({"margin_bp": -106.7, "long": 400, "short": 2600})
    pos = dict(_first_row("fld", 0.57, 0.19, None), job="j2", alpha="A2")
    decision = P.decide(fam, [neg, pos], {"first_is_full": True})

    assert decision.get("verdict") is None, "负向强信号被当成假象丢掉了"
    assert fam["flipped"] == 1
    # 取反行被识别出来，但没有进候选池
    flip = fam["flip_rows"][0]
    assert flip["expr"].startswith("reverse(")
    assert round(flip["sharpe"], 2) == 1.85 and round(flip["fitness"], 2) == 2.76
    assert round(flip["margin_bp"], 1) == 106.7
    assert (flip["long"], flip["short"]) == (2600, 400)
    assert flip["origin_alpha"] == "Afld"
    assert all(not r.get("flipped") for r in fam["full_rows"]), "取反行混进了候选池"
    # 兄弟行只有 0.57/0.19（不够 usable），真正强的只有取反行 ⇒ 必须按 reverse(expr) 重跑一条真 alpha
    assert decision["next"] == "CONFIRM"
    assert fam.get("flip_resim") is True
    assert all(c["expr"].startswith("reverse(") for c in decision["cases"])


def test_flip_with_real_strong_sibling_uses_the_real_alpha_for_pc():
    """取反行 + 一条本来就够强的真实行：必须用真实那条去查 PC，绝不能拿取反行的原式 ID。"""
    fam = _family()
    neg = _first_row("fld", -1.85, -2.76, None)
    neg.update({"margin_bp": -106.7, "long": 400, "short": 2600})
    real = dict(_first_row("fld", 1.30, 1.20, None), job="j2", alpha="A2")
    real.update({"margin_bp": 40.0, "long": 1500, "short": 1500})
    decision = P.decide(fam, [neg, real], {"first_is_full": True})

    assert decision.get("verdict") is None
    assert fam["flipped"] == 1
    assert decision["next"] == "PC_WAIT"
    assert decision["pc_request"] == ["A2"]        # 只查真实那条
    assert all(not r.get("flipped") for r in fam["full_rows"])


def test_flip_only_family_resimulates_before_asking_pc():
    """家族里只有取反行时，必须先按 reverse(expr) 重跑一条真 alpha，再进 PC_WAIT。

    否则会拿原式 ID 去查 PC（查到反过来的那条 PnL），并把它当 base —— 用户照着提交会交成负 Sharpe。
    """
    fam = _family()
    neg = _first_row("fld", -1.85, -2.76, None)
    neg.update({"margin_bp": -106.7, "long": 400, "short": 2600})
    decision = P.decide(fam, [neg], {"first_is_full": True})

    assert decision.get("verdict") is None
    assert decision["next"] == "CONFIRM"
    assert fam.get("flip_resim") is True
    assert fam["full_rows"] == []                      # 没有真实 alpha 就不许有候选
    assert all(c["expr"].startswith("reverse(") for c in decision["cases"])


def test_no_yearly_keeps_old_behaviour():
    """拿不到逐年数据时必须退回老逻辑，不能因为「没数据」就放行。"""
    fam = _family()
    decision = P.decide(fam, [_first_row("fld", 0.54, 0.36, None)], {})
    assert decision["verdict"] == "NO_SEED"


def test_full_period_strong_recent_dead_still_rejected():
    """全期 1.06 但 2023 已翻负 —— 老规则会放进来，新通道不能把它捞回来。"""
    fam = _family()
    row = _first_row("fld", 1.06, 0.55, [[2022, 0.63], [2023, -0.03]])
    decision = P.decide(fam, [row], {})
    assert decision["verdict"] == "NO_SEED"


def test_rescue_is_unlimited_by_default():
    """用户 2026-11-24：不设每日上限。默认 20 个族、同一个数据集也全部放行。"""
    ctx = {}
    for i in range(20):
        row = _first_row(f"f{i}", 0.5, 0.3, [[2022, 1.5], [2023, 1.2]])
        assert P.decide(_family(f"f{i}", "dsX"), [row], ctx)["next"] == "CONFIRM"
    assert ctx["recent_rescues"] == 20


def test_rescue_respects_daily_and_per_dataset_caps():
    ctx = {"recent_cap": 2}
    ok = [_first_row("a", 0.5, 0.3, [[2022, 1.5], [2023, 1.2]]),
          _first_row("b", 0.5, 0.3, [[2022, 1.5], [2023, 1.2]])]
    assert P.decide(_family("a", "ds1"), [ok[0]], ctx)["next"] == "CONFIRM"
    assert P.decide(_family("b", "ds2"), [ok[1]], ctx)["next"] == "CONFIRM"
    # 日配额用完后第 3 个族不能再救
    third = _first_row("c", 0.5, 0.3, [[2022, 1.5], [2023, 1.2]])
    assert P.decide(_family("c", "ds3"), [third], ctx)["verdict"] == "NO_SEED"
    # 设了单库上限 2 个：第 2 个放行，第 3 个被单库上限挡住
    ctx2 = {"recent_per_dataset": 2}
    assert P.decide(_family("a", "dsX"), [ok[0]], ctx2)["next"] == "CONFIRM"
    assert P.decide(_family("b", "dsX"), [ok[1]], ctx2)["next"] == "CONFIRM"
    assert P.decide(_family("c", "dsX"), [third], ctx2)["verdict"] == "NO_SEED"



def test_rescue_counter_resets_on_a_new_day(monkeypatch):
    """配额只活在内存里，不按日重置的话跑满 12 个就永远救不了了。"""
    ctx = {"recent_cap": 1, "recent_rescues": 1, "recent_rescue_by_dataset": {"ds1": 1},
           "recent_rescue_day": "2000-01-01"}
    monkeypatch.setattr(P.time, "strftime", lambda fmt: "2026-11-24")
    assert P._rescue_budget(ctx, _family("x", "ds1")) is True
    assert ctx["recent_rescues"] == 1                  # 新的一天从 0 重新计
    assert ctx["recent_rescue_day"] == "2026-11-24"
    assert P._rescue_budget(ctx, _family("y", "ds2")) is False   # 当天配额已用完





# ── 批量模拟（2026-11-24：平台按次算槽，一批只占 1 槽）────────────────────
class BatchBrain(FakeBrain):
    """POST 一个列表 = 1 个父模拟（占 1 槽）；父模拟完成后给 children，子模拟各自给 alpha。"""

    def __init__(self, clock, lose_parents=(), reject_first=0, must_match=(), shuffle=False, **kw):
        super().__init__(clock, **kw)
        self.parents, self.lose_parents, self.batch_sizes = {}, set(lose_parents), []
        self.reject_first = reject_first
        self.must_match = [("simulationMode", "simulation_mode")] + list(must_match)
        self.shuffle = shuffle
        self.rejected = []

    def running(self):
        return (sum(1 for s in self.sims.values() if s["ticks"] > 0 and not s.get("child"))
                + sum(1 for p in self.parents.values() if p["ticks"] > 0))

    def _request(self, method, url, **kw):
        path = urlparse(url).path
        if method == "POST" and isinstance(kw.get("json"), list):
            assert 2 <= len(kw["json"]) <= 10
            for key, snake in self.must_match:          # 平台实测：同一批的设置必须兼容
                if len({json.dumps(b["settings"].get(key)) for b in kw["json"]}) > 1:
                    self.rejected.append(snake)
                    return resp(400, {"errors": [f"Multi-simulations require compatible settings: "
                                                 f"multiple values for {snake}"]})
            if self.reject_first > 0 or self.running() >= self.limit:
                self.reject_first = max(0, self.reject_first - 1)
                return resp(429, {"detail": "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"})
            self.n += 1
            self.posts += 1
            kids = []
            for i, body in enumerate(kw["json"]):
                cid = f"C{self.n}x{i}"
                self.sims[cid] = {"body": body, "ticks": 0, "child": True}
                kids.append(cid)
            self.parents[f"P{self.n}"] = {"children": kids, "ticks": 3}
            self.batch_sizes.append(len(kids))
            self.max_running = max(self.max_running, self.running())
            return resp(201, headers={"Location": f"{sm.API}/simulations/P{self.n}"}, text="")
        if m := re.match(r"^/simulations/(P\d+)$", path):
            if m.group(1) in self.lose_parents:
                return resp(404, {"detail": "Not found"})
            par = self.parents[m.group(1)]
            if par["ticks"] > 0:
                par["ticks"] -= 1
                return resp(200, {"progress": 0.5}, {"Retry-After": "5"})
            kids = list(reversed(par["children"])) if self.shuffle else par["children"]
            return resp(200, {"status": "COMPLETE", "children": kids})
        if m := re.match(r"^/simulations/(C\d+x\d+)$", path):
            # 🔴 2026-11-28：'C2x0' → 'A2x0' 只有 4 位，平台真实 id 是 8 位。
            # 这个假 id 会被 wb_queue 的 ALPHA 正则拒绝 ⇒ 自动交接在测试里永远看不到。
            # 改用同样风格的定长 id（保持可读性，但不撞 8 位校验）。
            aid = "A" + m.group(1)[1:].ljust(7, "0")
            if aid not in self.alphas:
                self._alpha(aid, self.sims[m.group(1)]["body"])
            return resp(200, {"status": "COMPLETE", "alpha": aid})
        if path.startswith("/users/self/alphas"):
            for pid in self.lose_parents:
                for cid in self.parents.get(pid, {}).get("children", []):
                    hid = "H" + cid[1:].ljust(7, "0")
                    if hid not in self.alphas:
                        self._alpha(hid, self.sims[cid]["body"])
                        self.alphas[hid]["dateCreated"] = sm.iso(self.clock())
        return super()._request(method, url, **kw)


def batch_machine(tmp_path, name, brain, clock, batch=7, daily_cap=4800):
    return sm.SmartMachine(name, brain, root=tmp_path, slots=6, clock=clock, sleep=clock.sleep,
                           log=lambda *_: None, reuse_index={}, batch=batch, daily_cap=daily_cap)


def test_batch_pipeline_same_verdicts_and_one_slot_per_batch(tmp_path, monkeypatch):
    build(tmp_path, "bt", FIELDS, monkeypatch)
    clock = Clock()
    brain = BatchBrain(clock)
    m = drive(batch_machine(tmp_path, "bt", brain, clock), clock)
    verdicts = {c["field"]: c["verdict"] for c in m.state["closed"].values()}
    assert verdicts == {"good_field": "READY", "pc_field": "NEAR",
                        "dead_field": "NO_SEED", "art_field": "ANOMALY"}
    assert brain.max_running <= 6                       # 在途父模拟 ≤ 槽位
    assert 1 < max(brain.batch_sizes) <= 7
    keys = [j["jobkey"] for j in m.jobs.values()]
    assert len(keys) == len(set(keys))
    assert not m.state["batches"] and not m.state["inflight"]
    ok = [r for r in m.results.values() if r["status"] == "OK"]
    assert ok and all(r["alpha"].startswith(("A", "H")) for r in ok)


def test_lost_batch_receipt_is_reconciled_job_by_job(tmp_path, monkeypatch):
    build(tmp_path, "bl", [("dsA", "good_field", 0), ("dsC", "dead_field", 12)], monkeypatch)
    clock = Clock()
    brain = BatchBrain(clock, lose_parents={"P1"})
    m = drive(batch_machine(tmp_path, "bl", brain, clock), clock)
    verdicts = {c["field"]: c["verdict"] for c in m.state["closed"].values()}
    assert verdicts == {"good_field": "READY", "dead_field": "NO_SEED"}
    events = sm.read_jsonl(tmp_path / "30_runs" / "_events.jsonl")
    assert sum(1 for e in events if e["kind"] == "reconciled") == brain.batch_sizes[0]
    assert not any(r["status"] == "UNVERIFIED" for r in m.results.values())


def test_batch_429_requeues_and_daily_cap_counts_every_job(tmp_path, monkeypatch):
    build(tmp_path, "bq", [("dsA", "good_field", 0), ("dsC", "dead_field", 12),
                           ("dsE", "dead_field_2", 12)], monkeypatch)
    clock = Clock()
    brain = BatchBrain(clock, reject_first=1)
    m = drive(batch_machine(tmp_path, "bq", brain, clock, daily_cap=12), clock, steps=400)
    assert m._count("posted") == 12 == sum(brain.batch_sizes)   # 7 + 5，上限按条数算
    events = sm.read_jsonl(tmp_path / "30_runs" / "_events.jsonl")
    assert any(e["kind"] == "throttled" for e in events)
    assert m._quota_left() == 0


def test_batch_one_is_the_old_single_post_path(tmp_path, monkeypatch):
    build(tmp_path, "b1", [("dsA", "good_field", 0)], monkeypatch)
    clock = Clock()
    brain = FakeBrain(clock)                           # 收到列表会直接断言失败
    m = drive(batch_machine(tmp_path, "b1", brain, clock, batch=1), clock)
    assert next(iter(m.state["closed"].values()))["verdict"] == "READY"


def test_batch_survives_restart_mid_flight(tmp_path, monkeypatch):
    build(tmp_path, "br", [("dsA", "good_field", 0), ("dsC", "dead_field", 12)], monkeypatch)
    clock = Clock()
    brain = BatchBrain(clock)
    factory = lambda: batch_machine(tmp_path, "br", brain, clock)  # noqa: E731
    m = drive(factory(), clock, crash_at=3, factory=factory)
    verdicts = {c["field"]: c["verdict"] for c in m.state["closed"].values()}
    assert verdicts == {"good_field": "READY", "dead_field": "NO_SEED"}
    keys = [j["jobkey"] for j in m.jobs.values()]
    assert len(keys) == len(set(keys))
    assert brain.posts == len(brain.batch_sizes) + sum(1 for s in brain.sims.values() if not s.get("child"))



# ── 配额日按北京时间 13:00 分界；调了很久没成功的自动交 WorkBuddy（2026-11-24）────────
def test_quota_day_splits_at_beijing_13(tmp_path, monkeypatch):
    build(tmp_path, "qd", [("dsA", "good_field", 0)], monkeypatch)
    clock = Clock()
    m = batch_machine(tmp_path, "qd", FakeBrain(clock), clock)
    bj = lambda h, mi=0, d=24: sm.datetime(2026, 11, d, h, mi, tzinfo=sm.timezone(sm.timedelta(hours=8))).timestamp()  # noqa: E731
    assert m._quota_day(bj(12, 59)) == "2026-11-23"
    assert m._quota_day(bj(13, 0)) == "2026-11-24"
    assert m._quota_day(bj(23, 59)) == "2026-11-24"
    assert m._quota_day(bj(0, 30, 25)) == "2026-11-24"      # 本地 0 点不再清零
    assert m._quota_day(bj(13, 0, 25)) == "2026-11-25"


def test_long_tuning_without_success_goes_to_workbuddy_queue(tmp_path, monkeypatch):
    build(tmp_path, "wb", FIELDS, monkeypatch)
    clock = Clock()
    m = batch_machine(tmp_path, "wb", BatchBrain(clock), clock)
    m.auto_wb_min_full = 1
    m = drive(m, clock)
    rows = sm.read_jsonl(tmp_path / "30_runs" / "workbuddy_queue.jsonl")
    fields = {r["field"]: r for r in rows}
    assert "pc_field" in fields                          # NEAR：只差相关性
    assert "good_field" not in fields                    # READY 不交
    assert "dead_field" not in fields and "art_field" not in fields
    row = fields["pc_field"]
    assert row["op"] == "add" and row["by"] == "machine" and row["full_runs"] >= 1
    assert "近失" in row["note"] and "FULL" in row["note"]



def test_batches_never_mix_quick_and_full(tmp_path, monkeypatch):
    build(tmp_path, "bm", FIELDS, monkeypatch)
    clock = Clock()
    brain = BatchBrain(clock)
    m = drive(batch_machine(tmp_path, "bm", brain, clock), clock)
    assert brain.rejected == []                          # 一次都没被拒
    verdicts = {c["field"]: c["verdict"] for c in m.state["closed"].values()}
    assert verdicts["good_field"] == "READY" and verdicts["pc_field"] == "NEAR"


def test_platform_reported_setting_is_learned_and_batches_split_by_it(tmp_path, monkeypatch):
    build(tmp_path, "bk", FIELDS, monkeypatch)
    clock = Clock()
    brain = BatchBrain(clock, must_match=[("decay", "decay")])
    m = drive(batch_machine(tmp_path, "bk", brain, clock), clock)
    assert m.state.get("batch_strict") == ["decay"]
    assert brain.rejected.count("decay") <= 1            # 学到后不再犯
    assert not m.state["solo"]
    verdicts = {c["field"]: c["verdict"] for c in m.state["closed"].values()}
    assert verdicts["good_field"] == "READY"



# ── 额度用完切到 Alphas = 0 字段（2026-11-25 平台：只用这些字段的模拟不计入 5000）──────
def write_free_list(tmp_path, fields, extra_zero=()):
    path = tmp_path / "foundation" / "free_fields_usa_top3000_d1.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"dataset": d, "field": f, "type": "MATRIX", "alphas": 0, "coverage": 0.9, "tested": False,
             "source": "free_pool"} for d, f in fields]
    path.write_text(json.dumps({"valid_through": "2099-12-31", "fields": rows,
                                "zero_fields": [f for _, f in fields] + list(extra_zero)}), encoding="utf-8")


def test_free_fields_run_after_paid_quota_is_used_up(tmp_path, monkeypatch):
    build(tmp_path, "fr", [("dsC", "dead_field", 12), ("dsC", "dead_field_2", 12)], monkeypatch)
    write_free_list(tmp_path, [("dsF", "good_field_free")])
    clock = Clock()
    clock.t += 5 * 3600                       # 北京时间 15 点左右开跑，测试期间不跨 13:00
    brain = BatchBrain(clock)
    m = drive(batch_machine(tmp_path, "fr", brain, clock, daily_cap=5), clock)
    assert m._count("paid") == 5                              # 付费的正好用到上限
    free_family = next(f for f in sm.read_jsonl(m.run_dir / "families.jsonl") if f["field"] == "good_field_free")
    assert free_family["verdict"] == "READY"                  # 免费分支（sector 分组等）照样能走完
    exprs = [m.jobs[j]["case"]["expr"] for j in free_family["jobs"]]
    assert all(m.jobs[j]["free"] for j in free_family["jobs"])
    assert not any("cap" in e or "trade_when" in e or "close" in e for e in exprs)
    assert m._count("posted") - m._count("paid") == len(free_family["jobs"]) - sum(
        1 for j in free_family["jobs"] if m.results[j]["status"] == "REUSED")
    progress = sm.read_json(m.run_dir / "progress.json")
    assert progress["quota_mode"] == "free" and progress["free_list"] is True


def test_quota_back_after_13_switches_to_paid_plan(tmp_path, monkeypatch):
    build(tmp_path, "fb2", [("dsC", "dead_field", 12)], monkeypatch)
    write_free_list(tmp_path, [("dsF", "good_field_free")])
    clock = Clock()
    clock.t += 5 * 3600
    m = batch_machine(tmp_path, "fb2", BatchBrain(clock), clock, daily_cap=1)
    today = m._quota_day()
    m.state["counters"]["paid"][today] = 1
    assert m._quota_left() == 0
    m._top_up()
    assert {f["field"] for f in m._active()} == {"good_field_free"}   # 额度用完：先开免费字段
    clock.t += 24 * 3600                                                # 第二天 13:00 以后
    assert m._quota_left() == 1
    m._top_up()
    assert "dead_field" in {f["field"] for f in m._active()}           # 额度恢复：回到主计划


def test_without_free_list_every_job_counts(tmp_path, monkeypatch):
    build(tmp_path, "nf", [("dsA", "good_field", 0)], monkeypatch)
    clock = Clock()
    m = drive(batch_machine(tmp_path, "nf", BatchBrain(clock), clock), clock)
    assert m._count("paid") == m._count("posted") > 0



def test_add_fields_directive_puts_new_datasets_in_front(tmp_path, monkeypatch):
    build(tmp_path, "af", [("dsC", "dead_field", 12), ("dsC", "dead_field_2", 12), ("dsA", "good_field", 0)], monkeypatch)
    write_ai(tmp_path, "af", directives=[{"op": "add_fields", "source": "trial", "fields": [
        {"dataset": "dsN", "field": "good_field_new", "type": "MATRIX", "alphas": 3},
        {"dataset": "dsA", "field": "good_field"}]}])
    clock = Clock()
    m = drive(batch_machine(tmp_path, "af", BatchBrain(clock), clock), clock)
    fams = sorted(sm.read_jsonl(m.run_dir / "families.jsonl"), key=lambda f: f["id"])
    assert [f["field"] for f in fams[:2]] == ["good_field_new", "good_field"]      # 插到最前面
    plan = sm.read_json(m.run_dir / "plan.json")
    assert [f["field"] for f in plan["fields"]].count("good_field") == 1          # 已在计划里的不重复追加
    assert plan["fields"][-1]["field"] == "good_field_new"
    applied = sm.read_jsonl(m.run_dir / "ai" / "applied.jsonl")
    assert applied and applied[0]["ok"]
    assert len({f["field"] for f in fams}) == len(fams)                           # 每个字段只开一次


def test_add_fields_waits_for_paid_quota(tmp_path, monkeypatch):
    build(tmp_path, "aq", [("dsC", "dead_field", 12)], monkeypatch)
    write_free_list(tmp_path, [("dsF", "good_field_free")])
    clock = Clock()
    clock.t += 5 * 3600
    m = batch_machine(tmp_path, "aq", BatchBrain(clock), clock, daily_cap=1)
    m.state["counters"]["paid"][m._quota_day()] = 1
    assert m._apply_directive({"op": "add_fields", "fields": [{"dataset": "dsN", "field": "new_one"}]}) is None
    m._top_up()
    assert "new_one" not in {f["field"] for f in m._active()}                     # 额度用完时不开付费的试水字段
    clock.t += 24 * 3600
    m._top_up()
    assert "new_one" in {f["field"] for f in m._active()}



def test_submit_time_checks_pending_are_not_failures():
    detail = {"mode": "FULL", "margin_bp": 5.0, "turnover": 0.2, "long": 1500, "short": 1500,
              "checks": {"DATA_DIVERSITY": ("PENDING", None, None), "REGULAR_SUBMISSION": ("PENDING", None, None),
                         "MATCHES_THEMES": ("PENDING", None, None),
                         **{n: ("PASS", None, None) for n in P.REQUIRED_CHECKS}}}
    v = P.final_verdict(detail, 0.62, 0.40, [[2022, 1.2], [2023, 1.1]])
    assert v["status"] == "READY" and v["pending"] == [] and v["fails"] == []
    v = P.final_verdict(detail, None, None, [[2022, 1.2], [2023, 1.1]])
    assert v["status"] == "PENDING" and set(v["pending"]) == {"PROD_CORRELATION", "SELF_CORRELATION"}
    detail["checks"]["DATA_DIVERSITY"] = ("FAIL", None, None)                  # 真的 FAIL 照样算
    assert "DATA_DIVERSITY" in P.final_verdict(detail, 0.62, 0.40, [[2022, 1.2], [2023, 1.1]])["fails"]


def test_unread_pc_is_pc_unknown_not_final_fail():
    fam = {"id": "f1", "field": "x", "dataset": "ds", "stage": "FINAL_WAIT", "legged": True,
           "final_rows": {"A1": {"alpha": "A1", "expr": "rank(x)"}}}
    pend = {"status": "PENDING", "fails": [], "pending": ["PROD_CORRELATION", "SELF_CORRELATION", "LOW_SUB_UNIVERSE_SHARPE"],
            "pc": None, "sc": None, "tail": {}}
    out = P.after_final(fam, {"A1": pend}, {})
    assert out["verdict"] == "PC_UNKNOWN" and "未出齐" in out["reason"]
    fail = {**pend, "fails": ["LOW_SUB_UNIVERSE_SHARPE"], "pending": ["PROD_CORRELATION"], "status": "FAIL"}
    out = P.after_final({**fam, "final": None}, {"A1": fail}, {})
    assert out["verdict"] == "FINAL_FAIL" and out["reason"].startswith("终审未过：LOW_SUB_UNIVERSE_SHARPE（另有未出")



# ── Codex 2026-11-25 审查：批量串单 / POST 重发 / 终审缺数据 / FULL 没收齐 ─────────────
def test_reordered_batch_children_are_matched_by_expression_and_settings(tmp_path, monkeypatch):
    build(tmp_path, "rs", FIELDS, monkeypatch)
    clock = Clock()
    brain = BatchBrain(clock, shuffle=True)               # 平台把子回执倒过来给
    m = drive(batch_machine(tmp_path, "rs", brain, clock), clock)
    verdicts = {c["field"]: c["verdict"] for c in m.state["closed"].values()}
    assert verdicts == {"good_field": "READY", "pc_field": "NEAR",
                        "dead_field": "NO_SEED", "art_field": "ANOMALY"}
    ok = [r for r in m.results.values() if r["status"] == "OK"]
    assert ok and not [r for r in m.results.values() if r["status"] == "UNVERIFIED"]
    for r in ok:                                           # 每条指标都对应自己的表达式和设置
        job, alpha = m.jobs[r["job"]], brain.alphas[r["alpha"]]
        assert sm.tokenize(alpha["regular"]["code"]) == sm.tokenize(job["case"]["expr"])
        assert alpha["settings"]["decay"] == job["settings"]["decay"]
        assert alpha["settings"]["neutralization"] == job["settings"]["neutralization"]
    assert len({r["alpha"] for r in ok}) == len(ok)       # 一个 alpha 只给一个作业
    events = sm.read_jsonl(tmp_path / "30_runs" / "_events.jsonl")
    assert any(e["kind"] == "batch_reordered" for e in events)
    assert not m.state.get("pools")


def test_simulation_post_is_sent_once_on_timeout(tmp_path, monkeypatch):
    build(tmp_path, "po", [("dsA", "good_field", 0)], monkeypatch)
    clock = Clock()
    brain = BatchBrain(clock)

    class Session:
        calls = 0

        def request(self, method, url, **kw):
            Session.calls += 1
            if Session.calls == 1:
                brain._request(method, url, **kw)          # 平台其实收到了
                raise TimeoutError("read timed out")       # 但响应没回来
            return brain._request(method, url, **kw)

    brain.s = Session()
    m = batch_machine(tmp_path, "po", brain, clock)
    m.step()
    assert Session.calls == 1                              # 不在底层重发
    assert brain.posts == 1
    m = drive(m, clock)
    assert next(iter(m.state["closed"].values()))["verdict"] == "READY"
    keys = [j["jobkey"] for j in m.jobs.values()]
    assert len(keys) == len(set(keys))


def test_final_needs_required_checks_and_two_tail_years():
    full = {"mode": "FULL", "margin_bp": 5.0, "turnover": 0.2, "long": 1500, "short": 1500,
            "checks": {n: ("PASS", None, None) for n in P.REQUIRED_CHECKS}}
    assert P.final_verdict(full, 0.6, 0.4, [[2022, 1.0], [2023, 0.8]])["status"] == "READY"
    empty = {**full, "checks": {}}
    v = P.final_verdict(empty, 0.6, 0.4, [[2022, 1.0], [2023, 0.8]])
    assert v["status"] == "PENDING" and "MISSING_LOW_SUB_UNIVERSE_SHARPE" in v["pending"]
    for yearly in (None, [], [[2023, 0.8]]):
        v = P.final_verdict(full, 0.6, 0.4, yearly)
        assert v["status"] == "PENDING" and "YEARLY" in v["pending"]
    assert "TAIL_DEAD" in P.final_verdict(full, 0.6, 0.4, [[2022, 1.0], [2023, -0.1]])["fails"]


def test_full_with_no_valid_receipts_is_incomplete_not_quick_artifact():
    fam = {"id": "f1", "field": "x", "dataset": "ds", "stage": "CONFIRM"}
    rows = [{"job": "j1", "status": "UNVERIFIED", "alpha": None, "sharpe": None, "fitness": None, "expr": "rank(x)"}]
    out = P.decide(fam, rows, {})
    assert out["verdict"] == "INCOMPLETE"
    rows = [{"job": "j1", "status": "OK", "alpha": "A1", "sharpe": 0.4, "fitness": 0.1, "turnover": 0.2,
             "expr": "rank(x)", "settings": {}}]
    assert P.decide({**fam}, rows, {})["verdict"] == "QUICK_ARTIFACT"


def test_incomplete_first_stage_does_not_count_toward_dataset_dry(tmp_path, monkeypatch):
    build(tmp_path, "dd", [("dsA", "good_field", 0)], monkeypatch)
    clock = Clock()
    brain = FakeBrain(clock, lose={"S1", "S2", "S3", "S4", "S5"}, history=False)
    m = drive(batch_machine(tmp_path, "dd", brain, clock, batch=1), clock)
    fam = next(iter(m.state["closed"].values()))
    assert fam["verdict"] == "INCOMPLETE"
    assert m._dataset("dsA")["fields"] == 0



# ── 用户 2026-11-25：一阶 Sharpe ≥ 1.2 且 Fitness ≥ 0.8 必须升阶调优 ──────────────
def test_strong_quick_seed_is_tuned_even_if_full_is_weak(tmp_path, monkeypatch):
    build(tmp_path, "sq", [("dsW", "weakfull_field", 0), ("dsS", "softseed_field", 0)], monkeypatch,
          mode="QUICK")
    clock = Clock()
    m = drive(batch_machine(tmp_path, "sq", BatchBrain(clock), clock), clock)
    fams = {f["field"]: f for f in sm.read_jsonl(m.run_dir / "families.jsonl")}
    strong = fams["weakfull_field"]
    assert strong["strong_seed"] and strong.get("weak_full")
    assert strong["verdict"] == "READY"                       # FULL 1.1/0.45 → 分组后 2.0/1.3
    assert any(m.jobs[j]["stage"] == "GROUP" for j in strong["jobs"])
    assert fams["softseed_field"]["verdict"] == "QUICK_ARTIFACT"   # 1.3/0.65 不是强种子，照旧


def test_all_strong_rows_go_to_full():
    fam = {"id": "f1", "field": "x", "dataset": "ds", "stage": "FIRST"}
    rows = [{"job": f"j{i}", "status": "OK", "alpha": f"A{i}", "sharpe": sh, "fitness": fit, "turnover": 0.2,
             "expr": f"op{i}(x)", "mechanism": "same", "settings": {}, "long": 1500, "short": 1500}
            for i, (sh, fit) in enumerate([(1.5, 0.9), (1.4, 0.85), (1.3, 0.82), (1.25, 0.7)])]
    out = P.decide(fam, rows, {})
    assert out["next"] == "CONFIRM" and fam["strong_seed"]
    confirmed = {c["parent_alpha"] for c in out["cases"] if c["mechanism"] == "full_confirm"}
    assert {"A0", "A1", "A2"} <= confirmed                  # 同一机制的 3 条强种子都送 FULL（此测试不经过 wb_queue，短 id 无妨）


class RewriteBrain(BatchBrain):
    """模拟平台改写某个数据集的回测设置（institutions6 那种：整批都对不上）。"""

    def _alpha(self, aid, body):
        super()._alpha(aid, body)
        if "inst_field" in body["regular"]:
            self.alphas[aid]["settings"] = {**body["settings"], "truncation": 0.05}


def test_mismatch_is_logged_with_setting_diff(tmp_path, monkeypatch):
    build(tmp_path, "mm", [("dsI", "inst_field", 3)], monkeypatch)
    clock = Clock()
    m = drive(batch_machine(tmp_path, "mm", RewriteBrain(clock, history=False), clock), clock)
    rows = sm.read_jsonl(m.run_dir / "mismatch.jsonl")
    assert rows and all(r["settings_diff"] == {"truncation": {"job": 0.08, "platform": 0.05}} for r in rows)
    assert all(r["same_tokens"] is True and r["field"] == "inst_field" for r in rows)
    assert next(iter(m.state["closed"].values()))["verdict"] == "INCOMPLETE"


def test_families_waiting_for_pc_do_not_block_new_fields(tmp_path, monkeypatch):
    build(tmp_path, "wo", [(f"ds{i}", f"dead_field_{i}", 12) for i in range(8)], monkeypatch)
    clock = Clock()
    m = batch_machine(tmp_path, "wo", BatchBrain(clock), clock)
    m.max_open = 3
    for i in range(3):
        m._open_family(m.plan["fields"][i])["stage"] = "PC_WAIT"
    m.state["cursor"] = 3
    m.state["pending"] = []
    m._top_up()
    assert len([f for f in m._active() if f["stage"] == "FIRST"]) == 3        # 等读数的 3 个不占名额



# ── 2026-11-26 实测修正：门控只在换手越界时才试 ─────────────────────────────
# 依据：168 条 wave_*_timing 批、42 个门控、同字段配对 ΔSharpe —— 中位数为正的 0 个。
# 换手带内还撒门控 = 每族净亏 3 条 FULL。旧测试 test_gate_runs_even_when_turnover_is_in_band
# 断言的正是被证伪的旧行为，已替换成下面两条。
def _group_family(tvr, **extra):
    base = {"expr": "group_zscore(rank(x),sector)", "settings": {"simulationMode": "FULL"}, "status": "OK",
            "alpha": "B1", "sharpe": 1.8, "fitness": 1.1, "turnover": tvr, "long": 1500, "short": 1500}
    fam = {"id": "f1", "field": "x", "dataset": "ds", "stage": "GROUP", "base": dict(base),
           "full_rows": [dict(base, stage="GROUP")], **extra}
    row = {**base, "job": "j1", "alpha": "G1", "arm": "group|group_zscore|sector", "stage": "GROUP"}
    return fam, [row]


# ── 2026-11-27：日配额 vs 并发限制必须分开处理 ─────────────────────────────
# 血的教训：昨晚 19:43 配额刷到 5000，19:45 只剩 452（53 秒烧掉 4548 次），20:00 撞日限。
# 旧代码把 DAILY_* 也当成「并发满，等 300 秒再试」，于是每秒重试到早上 —— 9754 次无效消耗。
def test_daily_limit_marks_quota_exhausted_and_stops():
    """读到 DAILY_SIMULATION_LIMIT_EXCEEDED ⇒ 当日额度直接清零，不再重试。"""
    import types
    m = SimpleNamespace(
        daily_cap=100,
        state={"counters": {"paid": {"2026-11-27": 10}}, "seq": {}},
        dirty=False, _event=lambda *a, **k: None, clock=lambda: 0,
        _quota_day=lambda: "2026-11-27",
        _count=lambda k: m.state["counters"]["paid"].get("2026-11-27", 0),
    )
    m._quota_left = types.MethodType(lambda self: self.daily_cap - self._count("paid"), m)
    ok = sm.SmartMachine._quota_exhausted_by_platform(m, resp(429, {"detail": "DAILY_SIMULATION_LIMIT_EXCEEDED"}))
    assert ok is True
    assert m._quota_left() == 0, "日配额用完必须让 _quota_left 归零，否则主循环会继续投"


def test_concurrent_limit_does_not_zero_daily_quota():
    """CONCURRENT_* 只是并发满，等一会儿会好 —— 不能误判成日配额用完。"""
    import types
    m = SimpleNamespace(
        daily_cap=100,
        state={"counters": {"paid": {"2026-11-27": 10}}, "seq": {}},
        dirty=False, _event=lambda *a, **k: None, clock=lambda: 0,
        _quota_day=lambda: "2026-11-27",
        _count=lambda k: m.state["counters"]["paid"].get("2026-11-27", 0),
    )
    m._quota_left = types.MethodType(lambda self: self.daily_cap - self._count("paid"), m)
    ok = sm.SmartMachine._quota_exhausted_by_platform(m, resp(429, {"detail": "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"}))
    assert ok is False
    assert m._quota_left() == 90, "并发满不该动日配额"


def test_gate_skipped_when_turnover_in_band():
    """换手在 15~30% 带内 ⇒ 不试门控，直接进终审。"""
    for tvr in (0.15, 0.22, 0.30):
        fam, rows = _group_family(tvr)
        out = P.decide(fam, rows, {})
        assert out["next"] != "GATE", tvr
        assert "cases" not in out or not any(c["expr"].startswith("trade_when(") for c in out["cases"])


def test_gate_runs_when_turnover_over_band():
    """换手超过带上沿 ⇒ 才试门控，且只试实测唯一接近 0 的那个闸门。"""
    fam, rows = _group_family(0.45)
    out = P.decide(fam, rows, {})
    assert out["next"] == "GATE"
    assert len(out["cases"]) >= 1
    assert all(c["expr"].startswith("trade_when(") for c in out["cases"])
    # 只用 GATE_GOOD 里的闸门，不再无差别撒 10 个
    assert len(out["cases"]) <= len(P.GATE_GOOD) * 2     # ×2 = 两种平仓条件


def test_gate_arms_built_from_good_list_only():
    """GATE_GOOD 是实测筛出来的白名单；不在里面的闸门不再被自动派发。"""
    assert P.GATE_GOOD and all(isinstance(g, str) for g in P.GATE_GOOD)
    assert "ts_corr(close,volume,5) < 0" in P.GATE_GOOD


def test_gate_exits_include_stop_loss_variant():
    expr = P.arm_expr("gate|ts_arg_max(volume,5) == 0|stop", "rank(x)")
    assert expr == "trade_when(ts_arg_max(volume,5) == 0,rank(x),abs(returns) > 0.1)"
    assert P.arm_expr("gate|ts_arg_max(volume,5) == 0", "rank(x)").endswith(",-1)")
    assert len(P.GATE_ARMS) == 2 * len(P.GATES)
    assert P.validate_directive({"op": "arm_result", "arm": "gate|ts_arg_max(volume,5) == 0|stop", "ok": True}) is None


def test_gate_worse_than_base_keeps_base():
    fam, rows = _group_family(0.45)          # 换手越界，才会真的进 GATE
    out = P.decide(fam, rows, {})
    assert out["next"] == "GATE"
    gate_rows = [{**c, "job": f"g{i}", "status": "OK", "alpha": f"T{i}", "sharpe": 0.9, "fitness": 0.4,
                  "turnover": 0.1, "long": 1500, "short": 1500} for i, c in enumerate(out["cases"])]
    fam["stage"] = "GATE"
    P.decide(fam, gate_rows, {})
    assert fam["base"]["alpha"] in ("B1", "G1")



# ── ASI/D1 Power Pool 规则档（2026-11-25）─────────────────────────────────────
def test_power_pool_operator_and_field_counting():
    assert P.count_ops("group_rank(ts_delta(ts_zscore(ebit/assets,252),252),country)") == 4
    assert P.count_fields("group_rank(ts_delta(ts_zscore(ebit/assets,252),252),country)") == 2
    assert P.count_ops("group_rank(ts_rank(ts_delta(anl69_x,20),120),country)") == 3
    assert P.count_ops("winsorize(ts_backfill(x,120),std=4)") == 1                      # ts_backfill 不算
    assert P.count_ops("trade_when(ts_corr(close,volume,5) < 0,rank(x),-1)") == 4      # -1 是字面量
    assert P.count_ops("-rank(x)") == 2
    assert P.count_fields("trade_when(ts_corr(close,volume,5) < 0,rank(x),-1)") == 3
    P.set_profile("power_pool")
    try:
        assert P.pp_ok("group_rank(ts_delta(ts_zscore(ebit/assets,252),252),country)")
        assert not P.pp_ok("rank(a)+rank(b)+rank(c)+rank(d)")                           # 4 个字段
        assert not P.pp_ok("rank(rank(rank(rank(rank(rank(rank(rank(rank(x)))))))))")   # 9 个算子
    finally:
        P.set_profile("regular")
    assert P.pp_ok("rank(a)+rank(b)+rank(c)+rank(d)")                                   # Regular 不限


class PPBrain(BatchBrain):
    def __init__(self, clock, jpn="PASS", **kw):
        super().__init__(clock, **kw)
        self.jpn, self.checks_read = jpn, 0

    def _request(self, method, url, **kw):
        if m := re.match(r"^/alphas/(\w+)/check$", urlparse(url).path):
            self.checks_read += 1
            return resp(200, {"is": {"checks": [
                {"name": "LOW_ROBUST_UNIVERSE_SHARPE", "result": "PASS"},
                {"name": "LOW_ASI_JPN_SHARPE", "result": self.jpn},
                {"name": "POWER_POOL_CORRELATION", "result": "PENDING"}]}})
        return super()._request(method, url, **kw)


def pp_plan(tmp_path, name, monkeypatch, fields, mode=None):
    build(tmp_path, name, fields, monkeypatch, mode=mode)
    path = tmp_path / "30_runs" / f"smart_{name}" / "plan.json"
    plan = sm.read_json(path)
    plan.update(profile="power_pool", daily_cap=900,
                settings={**plan["settings"], "region": "ASI", "universe": "MINVOL1M", "neutralization": "SLOW"})
    sm.save_json(path, plan)


def test_power_pool_plan_runs_with_country_groups_and_pp_limits(tmp_path, monkeypatch):
    pp_plan(tmp_path, "pp", monkeypatch, [("dsA", "good_field", 0), ("dsB", "pc_field", 5)])
    clock = Clock()
    brain = PPBrain(clock)
    try:
        m = drive(batch_machine(tmp_path, "pp", brain, clock), clock)
        assert m.daily_cap == 900 and m.profile["kind"] == "power_pool"
        verdicts = {c["field"]: c["verdict"] for c in m.state["closed"].values()}
        assert verdicts["good_field"] == "READY"
        assert verdicts["pc_field"] == "READY"                     # PC 0.86 在 Power Pool 不卡
        assert brain.checks_read >= 1                              # 终审读了提交检查
        exprs = [j["case"]["expr"] for j in m.jobs.values()]
        assert all(P.pp_ok(e) for e in exprs)
        assert any(e.startswith("group_rank(") and e.endswith(",country)") for e in exprs)   # 一阶 country 形态
        assert not any("pv13" in e or "bucket(rank(cap)" in e for e in exprs)
        assert not any(j["settings"].get("neutralization") == "STATISTICAL" for j in m.jobs.values())
    finally:
        P.set_profile("regular")


def test_power_pool_japan_robustness_fail_blocks_ready(tmp_path, monkeypatch):
    pp_plan(tmp_path, "pj", monkeypatch, [("dsA", "good_field", 0)])
    clock = Clock()
    try:
        m = drive(batch_machine(tmp_path, "pj", PPBrain(clock, jpn="FAIL"), clock), clock)
        fam = next(iter(m.state["closed"].values()))
        assert fam["verdict"] in ("FINAL_FAIL", "NEAR") and "LOW_ASI_JPN_SHARPE" in fam["reason"]
    finally:
        P.set_profile("regular")



def test_one_clean_alpha_keeps_family_out_of_final_fail():
    """硬项全过、只差 PC、本地 SC 达标 ⇒ 2026-11-26 起判「可交（PC 提交时才算）」，不再丢进 WB 队列。"""
    fam = {"id": "f1", "field": "x", "dataset": "ds", "stage": "FINAL_WAIT", "legged": True,
           "final_rows": {"A1": {"alpha": "A1", "expr": "rank(x)"}, "A2": {"alpha": "A2", "expr": "group_rank(rank(x),sector)"}}}
    verdicts = {"A1": {"status": "PENDING", "fails": [], "pending": ["PROD_CORRELATION"], "pc": None, "sc": 0.3, "tail": {}},
                "A2": {"status": "FAIL", "fails": ["LOW_SUB_UNIVERSE_SHARPE"], "pending": ["PROD_CORRELATION"],
                       "pc": None, "sc": 0.4, "tail": {}}}
    out = P.after_final(fam, verdicts, {})
    assert out["verdict"] == "SUBMITTABLE" and out["submittable"] == ["A1"]
    assert out.get("notify") is True and not out.get("handoff")   # 进面板可交栏 + 通知，不进 WB 队列


def test_clean_but_high_local_sc_stays_pc_unknown():
    """硬项全过但本地 SC 超 0.7：不能算可交，仍按「相关性未算出」处理。"""
    fam = {"id": "f2", "field": "x", "dataset": "ds", "stage": "FINAL_WAIT", "legged": True,
           "final_rows": {"B1": {"alpha": "B1", "expr": "rank(x)"}}}
    verdicts = {"B1": {"status": "PENDING", "fails": [], "pending": ["PROD_CORRELATION"],
                       "pc": None, "sc": 0.82, "tail": {}}}
    out = P.after_final(fam, verdicts, {})
    assert out["verdict"] == "PC_UNKNOWN" and out.get("handoff") is True


def test_shape_cases_add_target_tvr_arm():
    """换手出带时调参阶段要加 ts_target_tvr_decay；0~1 输出的表达式不加 hump（L3 会冻死）。"""
    fam = {"id": "f3", "field": "x", "dataset": "ds",
           "base": {"alpha": "C1", "expr": "group_rank(winsorize(ts_backfill(x,120),std=4),sector)",
                    "settings": {"decay": 16, "neutralization": "STATISTICAL"}, "turnover": 0.36}}
    mechs = [c["mechanism"] for c in P.shape_cases(fam, {})]
    assert "tvr22_decay" in mechs and "tvr22_hump" not in mechs      # group_rank 输出 0~1 ⇒ 不试 hump
    raw = {"id": "f4", "field": "y", "dataset": "ds",
           "base": {"alpha": "C2", "expr": "ts_backfill(y,120)",
                    "settings": {"decay": 4, "neutralization": "SUBINDUSTRY"}, "turnover": 0.05}}
    mechs = [c["mechanism"] for c in P.shape_cases(raw, {})]
    assert "tvr22_decay" in mechs and "tvr22_hump" in mechs          # 原始值域大 ⇒ 两条都试



# ── ASI Power Pool：确认后先读提交检查，日本 / Robust 对症修（Workshop 03 第 05 节，2026-11-25）──────
def test_pp_diagnose_and_repair_cases():
    P.set_profile("power_pool")
    try:
        d = P.pp_diagnose({"LOW_ASI_JPN_SHARPE": ["FAIL", 0.37, 1],
                           "LOW_ROBUST_UNIVERSE_SHARPE.WITH_RATIO": ["FAIL", 0.85, 1.24],
                           "LOW_ROBUST_UNIVERSE_RETURNS": ["FAIL", 0.022, 0.032],
                           "LOW_SUB_UNIVERSE_SHARPE": ["PASS", 1.1, 0.5]})
        assert d["fails"] == ["JPN", "ROBUST"] and d["jpn"][1] == 0.37
        assert P.pp_diagnose(None) is None
        assert P.pp_diagnose({"ALREADY_SUBMITTED": ["FAIL", None, None]}) is None
        assert P.pp_diagnose({"LOW_ASI_JPN_SHARPE": ["PASS", 1.2, 1]})["fails"] == []
        expr = "group_rank(ts_delta(winsorize(ts_backfill(vec_avg(x),120),std=4),5),country)"
        fam = {"field": "x", "base": {"expr": expr, "alpha": "B", "settings": {"decay": 4, "truncation": 0.08}}}
        mechs = {c["mechanism"]: c for c in P.pp_repair_cases(fam, d)}
        # 2026-11-27 按 Workshop 03 §05 扩充：补了中性化变体（COUNTRY/INDUSTRY/SECTOR）、
        # truncation 分档（0.05/0.03）、凸性形变（signed_power 1.5/2）。
        need = {"pp_fix_jpn_std5", "pp_fix_jpn_group_market", "pp_fix_jpn_group_industry",
                "pp_fix_robust_inner_cz", "pp_fix_robust_trunc05"}
        assert need <= set(mechs), f"缺修法：{need - set(mechs)}"
        assert "pp_fix_jpn_neut_country" in mechs
        assert "pp_fix_robust_trunc03" in mechs
        assert mechs["pp_fix_jpn_group_market"]["expr"].endswith("std=4),5),market)")
        assert "group_zscore(winsorize(ts_backfill(vec_avg(x),120),std=4),country)" in mechs["pp_fix_robust_inner_cz"]["expr"]
        assert mechs["pp_fix_robust_trunc05"]["settings"]["truncation"] == 0.05
        assert all(P.pp_ok(c["expr"]) for c in mechs.values())
        plain = {"field": "x", "base": {"expr": "rank(x)", "alpha": "B", "settings": {}}}
        only = P.pp_repair_cases(plain, {"fails": ["JPN"]})
        # 2026-11-27：无外分组时同时试 country 和 market（Workshop 03 §05 说 market 在 JPN 常更强），
        # 再加一条 COUNTRY 中性化（原 settings 没写中性化 ⇒ 视为未设置，补上最推荐的 COUNTRY）。
        assert [(c["expr"], c["settings"].get("neutralization")) for c in only] == [
            ("group_rank(rank(x),country)", None),
            ("group_rank(rank(x),market)", None),
            ("rank(x)", "COUNTRY"),
        ]
        assert P.outer_group("group_rank(a,densify(group_cartesian_product(industry,country)))") == (
            "group_rank", "a", "densify(group_cartesian_product(industry,country))")
    finally:
        P.set_profile("regular")


class PPFixBrain(BatchBrain):
    """提交检查的日本稳健性按表达式给值：jpn_of(code) → 数值。"""
    def __init__(self, clock, jpn_of, **kw):
        super().__init__(clock, **kw)
        self.jpn_of, self.checks_read = jpn_of, 0

    def _request(self, method, url, **kw):
        if m := re.match(r"^/alphas/(\w+)/check$", urlparse(url).path):
            self.checks_read += 1
            v = self.jpn_of(self.alphas[m.group(1)]["regular"]["code"])
            return resp(200, {"is": {"checks": [
                {"name": "LOW_ROBUST_UNIVERSE_SHARPE.WITH_RATIO", "result": "PASS", "value": 2.0, "limit": 1.8},
                {"name": "LOW_ASI_JPN_SHARPE", "result": "PASS" if v >= 1 else "FAIL", "value": v, "limit": 1},
                {"name": "POWER_POOL_CORRELATION", "result": "PENDING"}]}})
        return super()._request(method, url, **kw)


def test_power_pool_japan_fix_found_by_early_check(tmp_path, monkeypatch):
    pp_plan(tmp_path, "pf", monkeypatch, [("dsA", "good_field", 0)], mode="QUICK")
    clock = Clock()
    brain = PPFixBrain(clock, lambda code: 1.3 if "std=5" in code else 0.6)     # 0.6：挂但没到放弃线
    try:
        m = drive(batch_machine(tmp_path, "pf", brain, clock), clock)
        fam = next(iter(m.state["closed"].values()))
        fixes = sm.read_jsonl(m.run_dir / "pp_fixes.jsonl")
        # 一阶已经是 group_rank(...,country)（2026-11-26 起 PP 的默认截面形态），
        # 所以日本门的修法是「换分组」+「换中性化」（2026-11-27 按 Workshop 03 §05 补）。
        got = {f["fix"] for f in fixes}
        assert {"pp_fix_jpn_std5", "pp_fix_jpn_group_market", "pp_fix_jpn_group_industry"} <= got
        # ⚠️ neut_country 不会出现在 pp_fixes：它与 shape_cases 的 neut_country 表达式相同，
        # 被 _dedupe 正确合并成一条（同表达式不会重复投递，这是对的）。
        # 这里只断言分组修法都在，中性化交给 shape_cases 覆盖。
        assert any(f["fix"] == "pp_fix_jpn_std5" and f["jpn_after"] == 1.3 for f in fixes)
        assert fam["verdict"] == "READY", fam["reason"]
        exprs = [j["case"]["expr"] for j in m.jobs.values() if j["case"].get("stage") in ("GROUP", "GATE")]
        assert exprs and all("std=5" in e for e in exprs)             # 修好的那条当了后面分组/门控的基线
    finally:
        P.set_profile("regular")


def test_power_pool_japan_dead_stops_before_group(tmp_path, monkeypatch):
    pp_plan(tmp_path, "pd", monkeypatch, [("dsA", "good_field", 0)])
    clock = Clock()
    try:
        m = drive(batch_machine(tmp_path, "pd", PPFixBrain(clock, lambda code: 0.2), clock), clock)
        fam = next(iter(m.state["closed"].values()))
        assert fam["verdict"] == "FINAL_FAIL" and "LOW_ASI_JPN_SHARPE 修不上" in fam["reason"]
        assert not [j for j in m.jobs.values() if j["case"].get("stage") in ("GROUP", "GATE")]
    finally:
        P.set_profile("regular")


def test_regular_profile_never_reads_submit_check_early(tmp_path, monkeypatch):
    build(tmp_path, "rg", [("dsA", "good_field", 0)], monkeypatch)
    clock = Clock()
    brain = PPFixBrain(clock, lambda code: 0.2)
    m = drive(batch_machine(tmp_path, "rg", brain, clock), clock)
    assert brain.checks_read == 0 and not (m.run_dir / "pp_fixes.jsonl").exists()


def test_already_submitted_alpha_closes_family():
    fam = {"id": "f1", "field": "x", "dataset": "ds", "stage": "PC_WAIT",
           "pc_rows": {"A1": {"alpha": "A1", "expr": "rank(x)", "settings": {}}},
           "pp_checks": {"A1": {"ALREADY_SUBMITTED": ["FAIL", None, None]}}}
    out = P.after_pc(fam, {"A1": None}, {})
    assert out["verdict"] == "SUBMITTED" and "A1" in out["reason"]


def test_final_entry_does_not_require_platform_warning_line():
    """进终审的门槛是 FINAL_MIN(1.0/0.5)，不是平台 1.58 的警告线。

    真实形状（kq8leanO）：Sharpe 1.43 / Fit 1.29 / 换手 2.5% / margin 81bp / 零 FAIL。
    修前 final_eligible 用 prof("pass",(1.58,1.0)) 当进门线，这种货连终审都进不去，
    被判 EXHAUSTED 直接丢进 WorkBuddy 队列。
    """
    row = {"status": "OK", "alpha": "AAAAAAAA", "sharpe": 1.43, "fitness": 1.29,
           "turnover": 0.025, "margin_bp": 81.0, "long": 1402, "short": 1727,
           "expr": "winsorize(ts_backfill(preferred_earnings_revision_component_long_term_2,120),std=4)"}
    assert P.final_eligible(row) is True
    # 太弱的仍然进不去
    weak = dict(row, sharpe=0.9, fitness=0.4)
    assert P.final_eligible(weak) is False


def test_reconcile_waits_past_simulation_soft_timeout_before_reposting():
    """投递状态不明时，必须等过 RECON_WINDOW(35min) 才允许重投 —— 不能 6 分钟就重投。

    实测代价：families.jsonl 里 558 组「同表达式 + 同 FULL 模式」对应不同 alpha，
    平台并不对同 payload 去重。
    """
    now = [0.0]
    requeued = []

    class M:
        clock = staticmethod(lambda: now[0])
        state = {"inflight": {"j1": {"sent_at": 0.0}}, "attempts": {}, "pending": []}
        dirty = False

        def _find_in_history(self, job, since):
            return None

        def _event(self, kind, **kw):
            requeued.append(kind)

        def _record(self, job, status, **kw):
            requeued.append(status)

    job = {"job": "j1", "settings": {}, "jobkey": "k"}
    m = M()
    # 6 分钟：老逻辑这时已经重投了
    now[0] = 360
    assert sm.SmartMachine._reconcile(m, job, m.state["inflight"]["j1"], posting=True) is False
    assert "requeue" not in requeued, "6 分钟就重投 = 慢模拟被当成没投成"
    # 34 分钟：仍不该重投
    now[0] = 2040
    assert sm.SmartMachine._reconcile(m, job, m.state["inflight"]["j1"], posting=True) is False
    assert "requeue" not in requeued
    # 超过 35 分钟窗口：这时才允许重投
    now[0] = sm.RECON_WINDOW + 60
    sm.SmartMachine._reconcile(m, job, m.state["inflight"]["j1"], posting=True)
    assert "requeue" in requeued


def test_quota_sleep_survives_restart():
    """额度休眠要跨重启有效：重启后 ratelimit 读数过期，也不能按满并发投。"""
    now = [1000.0]

    class M:
        slots = 6
        ai = {"slot_cap": 6}
        clock = staticmethod(lambda: now[0])
        dirty = False
        state = {"ceiling": {}, "quota_sleep_until": 1600.0,
                 "ratelimit": {"remaining": 5000, "at": 0.0, "reset": 0.0}}   # 读数早已过期

        def _event(self, *a, **k):
            pass

    assert sm.SmartMachine._capacity(M()) == 0, "休眠期必须 0 槽，不能因为读数过期就满速投"
    now[0] = 1700.0
    assert sm.SmartMachine._capacity(M()) == 6, "到点后要自动恢复"
    assert "quota_sleep_until" not in M.state, "到点后要清标记"


def test_throttled_fill_is_not_progress():
    """429 打回不能算「有进展」。

    原来 _fill() 先把 posted 置 True 再 break，主循环看到 moved=True 只 sleep(1)，
    变成「投一次→429→睡1秒→再投」的死循环：11-26~11-27 两晚 19953 次无效请求
    （sm_usa_d1_sweet 10114 + sm_asi_pp 9829，两个 worker 各占一半）。
    """
    posted_calls = []

    class M:
        ai = {"paused": False}
        state = {"pending": ["j1"]}
        batch = 6

        def _capacity(self):
            return 6

        def _slots_used(self):
            return 0

        def _take_group(self, size, paid_left):
            return ["j1"]

        def _quota_left(self):
            return 100

        def _beat(self, force=False):
            pass

        def _post(self, job):
            posted_calls.append(job)
            return "throttled"

    assert sm.SmartMachine._fill(M()) is False, "被限流打回不算有进展，否则主循环只睡 1 秒"
    assert len(posted_calls) == 1, "限流后要立刻 break，不能在同一轮里反复投"


def test_throttle_backs_off_exponentially_and_blocks_capacity():
    """429 要指数退避，并且退避窗口内 _capacity 返回 0（一次请求都不发）。"""
    now = [1000.0]
    events = []

    class M:
        slots = 6
        ai = {"slot_cap": 6}
        clock = staticmethod(lambda: now[0])
        dirty = False
        state = {"ceiling": {}, "ratelimit": {"remaining": 5000, "at": 1000.0, "reset": 0.0}}

        def _event(self, kind, **kw):
            events.append((kind, kw))

        def _slots_used(self):
            return 0

    m = M()
    first = sm.SmartMachine._throttle(m, now[0])
    # 带 ±25% 抖动（两个 worker 不能按同一条曲线同步重试），所以判区间不判等号
    assert sm.THROTTLE_BACKOFF_BASE * 0.75 <= first <= sm.THROTTLE_BACKOFF_BASE * 1.25, \
        f"第一次退避应在 10 秒附近，实际 {first}"
    assert sm.SmartMachine._capacity(m) == 0, "退避窗口内必须是 0 槽"

    # 连续撞墙要翻倍，且封顶
    seen = [first]
    for _ in range(8):
        now[0] += 1
        seen.append(sm.SmartMachine._throttle(m, now[0]))
    assert 20 * 0.75 <= seen[1] <= 20 * 1.25, f"第二次要翻倍到 20 附近，实际 {seen}"
    assert 40 * 0.75 <= seen[2] <= 40 * 1.25, f"第三次要翻倍到 40 附近，实际 {seen}"
    assert max(seen) <= sm.THROTTLE_BACKOFF_MAX, f"要封顶 {sm.THROTTLE_BACKOFF_MAX}，实际 {max(seen)}"
    assert m.state["ceiling"]["value"] == 0, "slots_used=0 时 ceiling 不能再留 1 槽（那是空转源头）"

    # 到点恢复，投成功一次后清标记
    now[0] = m.state["throttle_until"] + 1
    assert sm.SmartMachine._capacity(m) == 6, "退避到点要恢复满并发"
    sm.SmartMachine._throttle_clear(m)
    assert "throttle_streak" not in m.state and "throttle_until" not in m.state


def test_small_region_uses_looser_final_gate():
    """HKG/IND 这类小池，进终审门槛要放宽到 0.8/0.3。

    实证：已提交并 ACTIVE 的 HKG ZYmpXAKn 是 sh=1.14 / fit=0.46，
    平台 LOW_SHARPE 与 LOW_FITNESS 都只给 WARNING。用 USA 的 1.0/0.5 会把它卡死。
    """
    # status 必须是 VALID 里的一员，否则 valid() 先挂，测不到门槛
    row = {"sharpe": 1.14, "fitness": 0.46, "turnover": 0.05, "status": "OK",
           "expr": "rank(ts_delta(ts_backfill(rsk62_return,120),5))", "alpha": "X"}
    assert P.final_eligible(row, "USA") is False, "USA 区 fit 0.46 不够"
    assert P.final_eligible(row, "HKG") is True, "HKG 区平台只给 WARNING，应该放行"
    assert P.final_eligible(row, "IND") is True
    assert P.final_min("HKG") == P.FINAL_MIN_SMALL
    assert P.final_min("USA") == P.FINAL_MIN
    assert P.final_min(None) == P.FINAL_MIN, "拿不到地区时按最严的 USA 处理"




def test_paid_platform_exhaustion_keeps_free_capacity():
    class M:
        slots = 4
        ai = {"slot_cap": 4}
        clock = staticmethod(lambda: 1000)
        daily_cap = 4200
        free_set = {"free_field"}
        state = {"ceiling": {}, "quota_sleep_until": 2000,
                 "ratelimit": {"remaining": 0, "at": 900, "reset": 1100}}
        def _count(self, name):
            return 45
    m = M()
    assert sm.SmartMachine._quota_left(m) == 0
    assert sm.SmartMachine._capacity(m) == 1
    m.state["throttle_until"] = 1100
    assert sm.SmartMachine._capacity(m) == 0
    m.state.pop("throttle_until")
    m.free_set = set()
    assert sm.SmartMachine._capacity(m) == 0
