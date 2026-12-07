"""Regression coverage for single-dimension progression and durable receipts."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import alpha_machine as machine
import machine_runner as runner
from jobkey import key_of_case


def wave_fixture(directory, fields):
    spec = {"settings": {"region": "USA", "delay": 1}}
    jobs = []
    for field in fields:
        case = {"tag": field, "expr": f"rank({field})", "fields": [field]}
        jobs.append({"job": field, "tag": field, "case": case, "jobkey": key_of_case(spec, case)})
    (directory / "jobs.jsonl").write_text(
        "\n".join(json.dumps(job) for job in jobs), encoding="utf8")
    return spec


def response(status, data=None, location=None):
    return SimpleNamespace(status_code=status, json=lambda: data, text="",
                           headers={"Location": location} if location else {})


def alpha(expr, spec):
    return {"type": "REGULAR", "regular": {"code": expr}, "settings": spec["settings"],
            "is": {"sharpe": 2.0, "fitness": 1.5, "turnover": .2}}


def test_resume_receipt_matches_children_by_expression(tmp_path):
    spec = wave_fixture(tmp_path, ("f1", "f2"))
    data = {"simulations/p1": {"status": "COMPLETE", "children": ["c2", "c1"]},
            "simulations/c1": {"alpha": "A1"}, "simulations/c2": {"alpha": "A2"},
            "alphas/A1": alpha("rank(f1)", spec), "alphas/A2": alpha("rank(f2)", spec)}
    posts = []

    def post(url, **kwargs):
        assert runner.read_json(tmp_path / "receipt.json")["phase"] == "sending"
        posts.append(kwargs["json"])
        return response(201, location="/simulations/p1")

    c = SimpleNamespace(s=SimpleNamespace(post=post, get=lambda url, **_: response(
        200, data[url.removeprefix(runner.API + "/")])))
    assert runner.step(c, tmp_path, spec, 4)[0] == "waiting"
    assert runner.step(c, tmp_path, spec, 4)[0] == "progress"
    assert runner.step(c, tmp_path, spec, 4)[0] == "done"
    assert len(posts) == 1
    assert {k: row["alpha"] for k, row in runner.wave._load_results(tmp_path).items()} == {
        "f1": "A1", "f2": "A2"}


def test_ambiguous_post_is_never_reissued(tmp_path):
    spec = wave_fixture(tmp_path, ("f1",))
    posts = []

    def post(url, **kwargs):
        assert isinstance(kwargs["json"], dict)
        posts.append(url)
        raise requests.Timeout()

    c = SimpleNamespace(s=SimpleNamespace(post=post))
    assert runner.step(c, tmp_path, spec, 4)[0] == "uncertain"
    assert runner.step(c, tmp_path, spec, 4)[0] == "uncertain"
    assert len(posts) == 1


def test_blacklist_update_preserves_receipt_and_blocks_pending_jobs(tmp_path, monkeypatch):
    spec = wave_fixture(tmp_path, ("f1", "f2", "f3"))
    blacklist = set()
    monkeypatch.setattr(runner.wave, "load_blacklist", lambda: blacklist)
    posted = []

    def post(url, **kwargs):
        posted.append(kwargs["json"]["regular"])
        return response(201, location="/simulations/p1")

    def get(url, **kwargs):
        if url.endswith("/simulations/p1"):
            return response(200, {"status": "COMPLETE", "alpha": "A1"})
        return response(200, alpha("rank(f1)", spec))

    client = SimpleNamespace(s=SimpleNamespace(post=post, get=get))
    assert runner.step(client, tmp_path, spec, 1)[0] == "waiting"
    blacklist.update(("f1", "f2"))
    assert runner.step(client, tmp_path, spec, 1)[0] == "progress"
    assert runner.step(client, tmp_path, spec, 1)[0] == "progress"
    assert runner.step(client, tmp_path, spec, 1)[0] == "waiting"
    assert posted == ["rank(f1)", "rank(f3)"]
    rows = runner.wave._load_results(tmp_path)
    assert rows["f1"]["status"] == "OK"
    assert rows["f2"]["status"] == "BLACKLISTED"
    assert len((tmp_path / "jobs.jsonl").read_text(encoding="utf8").splitlines()) == 3


def test_platform_429_retries_one_job_then_restores_batch_size(tmp_path):
    spec = wave_fixture(tmp_path, ("f1", "f2", "f3", "f4"))
    posted = []

    def post(url, **kwargs):
        body = kwargs["json"]
        posted.append(body)
        if len(posted) == 1:
            return response(429)
        return response(201, location=f"/simulations/p{len(posted)}")

    def get(url, **kwargs):
        if url.endswith("/simulations/p2"):
            return response(200, {"status": "COMPLETE", "alpha": "A1"})
        return response(200, alpha("rank(f1)", spec))

    client = SimpleNamespace(s=SimpleNamespace(post=post, get=get))
    assert runner.step(client, tmp_path, spec, 2)[0] == "retry"
    assert runner.step(client, tmp_path, spec, 2)[0] == "waiting"
    assert runner.step(client, tmp_path, spec, 2)[0] == "progress"
    assert runner.step(client, tmp_path, spec, 2)[0] == "waiting"
    assert [len(body) if isinstance(body, list) else 1 for body in posted] == [2, 1, 2]
    assert posted[1]["regular"] == "rank(f1)"
    assert [body["regular"] for body in posted[2]] == ["rank(f2)", "rank(f3)"]


def test_campaign_sends_and_collects_while_legacy_engine_is_locked(tmp_path, monkeypatch):
    runs = tmp_path / "30_runs"
    runs.mkdir()
    directory = runs / "alpha_machine_demo"
    directory.mkdir()
    wave_dir = runs / "wave_am_demo_00001_first"
    wave_dir.mkdir()
    spec = wave_fixture(wave_dir, ("f1",))
    monkeypatch.setattr(machine, "ROOT", tmp_path)
    monkeypatch.setattr(machine.wave, "_global_done_index", dict)
    monkeypatch.setattr(machine, "make_cases", lambda fields: [{"tag": "f1", "fields": ["f1"]}])
    monkeypatch.setattr(machine, "spec_for", lambda *args: {
        **spec, "tag": "am_demo_00001_first", "cases": [{"tag": "f1", "fields": ["f1"]}]})
    monkeypatch.setattr(machine, "prepare", lambda *args: wave_dir)
    monkeypatch.setattr(machine, "next_refinement", lambda *args: (None, []))
    monkeypatch.setattr(machine, "refinement_coverage", lambda *args: {})
    monkeypatch.setattr(machine.time, "sleep", lambda _: None)

    detail = alpha("rank(f1)", spec)
    client = SimpleNamespace(login=lambda: None, s=SimpleNamespace(
        post=lambda *_, **__: response(201, location="/simulations/p1"),
        get=lambda url, **_: response(200, detail if url.endswith("/alphas/A1")
                                      else {"status": "COMPLETE", "alpha": "A1"})))
    monkeypatch.setattr(machine.wave, "BrainClient", lambda: client)
    lock_type = machine.wave.EngineLock
    legacy_lock = lock_type(tmp_path / ".wave.lock")
    assert legacy_lock.acquire() is None
    monkeypatch.setattr(machine.wave, "EngineLock", lambda path=legacy_lock.path: lock_type(path))
    try:
        batch = {"dataset": "test", "pool": "sweet",
                 "fields": [{"dataset": "test", "field": "f1", "type": "MATRIX", "alphas": 0}]}
        plan = {"batches": [batch], "partner": "EUR", "settings": spec["settings"]}
        assert machine.drive(plan, directory, SimpleNamespace(name="demo", slots=2, idle_timeout=1)) == 0
        assert runner.wave._load_results(wave_dir)["f1"]["alpha"] == "A1"
        assert legacy_lock.path.exists()
    finally:
        legacy_lock.release()


def test_terminal_missing_metrics_is_a_gap_and_does_not_stall(tmp_path):
    spec = wave_fixture(tmp_path, ("f1",))
    c = SimpleNamespace(s=SimpleNamespace(
        post=lambda *_, **__: response(201, location="/simulations/s1"),
        get=lambda url, **_: response(200, {"status": "COMPLETE", "alpha": "A1"})
        if "/simulations/" in url else response(202)))
    assert runner.step(c, tmp_path, spec, 1)[0] == "waiting"
    for _ in range(runner.DETAIL_ATTEMPTS - 1):
        assert runner.step(c, tmp_path, spec, 1)[0] == "waiting"
    assert runner.step(c, tmp_path, spec, 1)[0] == "progress"
    assert runner.step(c, tmp_path, spec, 1)[0] == "done"
    assert runner.wave._load_results(tmp_path)["f1"]["status"] == "UNVERIFIED"


def test_group_then_timing_preserve_the_exact_parent_expression():
    parent = {"tag": "one", "expr": "ts_delta(vec_avg(f),5)", "fields": ["f"]}
    result = {"status": "OK", "sharpe": 1.5, "fitness": .9, "alpha": "A1"}
    stage, cases = machine.next_stage("first", [parent], {"one": result})
    assert stage == "group"
    assert [c["expr"] for c in cases] == [
        parent["expr"], "group_rank(ts_delta(vec_avg(f),5),industry)",
        "group_rank(ts_delta(vec_avg(f),5),subindustry)"]
    winner = cases[-1] | {"tag": "two"}
    stage, cases = machine.next_stage("group", [winner], {"two": result})
    assert stage == "timing"
    assert cases[0]["expr"] == winner["expr"]
    assert cases[1]["expr"] == f"trade_when(volume > ts_mean(volume,20),{winner['expr']},-1)"


def test_refinement_returns_to_first_order_when_no_second_order_candidate_passes():
    control = {"tag": "control", "expr": "rank(f)", "fields": ["f"], "control": True}
    grouped = {"tag": "group", "expr": "group_rank(rank(f),industry)", "fields": ["f"]}
    result = {"status": "OK", "sharpe": 1.25, "fitness": .75, "alpha": "A1"}
    stage, cases = machine.next_refinement("group", [control, grouped],
                                           {"control": result, "group": result}, {})
    assert stage == "probe"
    assert cases == []


def test_timing_covers_both_exits_on_the_exact_passing_grouped_parent():
    from machine_refine import refinement_coverage

    control = {"tag": "ctrl", "expr": "rank(f)", "fields": ["f"],
               "control": True, "family": "rank", "mechanism": "group_control"}
    expr = "group_rank(rank(f),densify(pv13_hierarchy23_sector))"
    grouped = {**control, "tag": "grp", "expr": expr, "control": False,
               "mechanism": "group_rank", "settings": {"decay": 6}}
    other = {**grouped, "tag": "other", "expr": "group_rank(rank(f),industry)"}
    good = {"status": "OK", "sharpe": 2.16, "fitness": 1.03, "turnover": .34}
    results = {"ctrl": {**good, "alpha": "A0", "fitness": 1.20, "turnover": .47},
               "grp": {**good, "alpha": "A1"},
               "other": {**good, "alpha": "A2", "fitness": .92}}
    parents = [control, grouped, other]
    stage, probes = machine.next_refinement("group", parents, results, {})
    assert stage == "probe"
    report = refinement_coverage("group", parents, results, probes)["f"]
    assert report["qualified_not_promoted"] == ["A2"]
    assert report["planned"] == report["verified"] == 3

    for i, c in enumerate(probes):
        c["tag"] = f"probe{i}"
    chosen = next(c for c in probes if c["parent_alpha"] == "A1" and c["control"])
    sampled = {chosen["tag"]: {**good, "alpha": "A1", "fitness": .9, "turnover": .29}}
    stage, cases = machine.next_refinement("probe", probes, sampled, {})
    measured = [c for c in cases if c["parent_alpha"] == "A1" and not c["control"]]

    assert stage == "timing"
    assert len(measured) == 40
    assert len({c["entry_condition"] for c in measured}) == 20
    assert {c["exit_condition"] for c in measured} == {"-1", "abs(returns) > 0.1"}
    assert all(c["expr"].endswith(f",{expr},{c['exit_condition']})") and
               c["settings"] == {"decay": 6} for c in measured)
    for i, c in enumerate(measured):
        c["tag"] = str(i)
    report = refinement_coverage("timing", measured, {"0": {"status": "UNVERIFIED"}})["f"]
    assert report["status"] == "INCOMPLETE_EVIDENCE"
    assert report["parent_coverage"] == [{"alpha": "A1", "planned": 40, "verified": 0}]


def test_probes_keep_in_band_seed_and_drop_steep_response():
    expr = "rank(ts_backfill(vec_avg(f),120))"
    base = {"expr": expr, "fields": ["f"], "family": "rank"}
    cases = [{**base, "tag": "near"}, {**base, "tag": "high", "grouping": "industry"}]
    near = {"status": "OK", "alpha": "N", "sharpe": 1.4, "fitness": .75, "turnover": .25}
    high = {**near, "alpha": "H", "sharpe": 2.4, "fitness": .95, "turnover": .52}
    stage, probes = machine.next_refinement("group", cases, {"near": near, "high": high}, {"decay": 4})
    assert stage == "probe"
    assert {c["parent_alpha"] for c in probes} == {"N", "H"}
    assert sum(c["parent_alpha"] == "H" and not c["control"] for c in probes) == 5
    decayed = next(c for c in probes if c["parent_alpha"] == "H"
                   and c["mechanism"] == "probe_decay_6")
    decayed["tag"] = "decayed"
    weak = {**high, "alpha": "D", "fitness": .62, "turnover": .43}
    assert machine.next_refinement("probe", [decayed], {"decayed": weak}, {}) == ("timing", [])
