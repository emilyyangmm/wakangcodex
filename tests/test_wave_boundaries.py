# -*- coding: utf-8 -*-
"""wave.py 三条边界回归（Codex 复核项）。

① 复用索引必须同时有 Sharpe 与 Fitness —— 否则会“标成复用→跳过→覆盖永不完成”
② seeds.json 必须收录证据齐全的 REUSED —— 否则复用种子被 FULL 复核漏掉
③ 种子导出抛异常时，锁仍必须释放 —— 否则留僵尸锁
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import wave  # noqa: E402

TAG = "unittest_wave"
D = ROOT / "30_runs" / f"wave_{TAG}"
PRIOR = ROOT / "30_runs" / "wave_unittest_prior"
SPEC = {"tag": TAG, "research_id": "R_TEST", "region": "USA", "universe": "TOP3000",
        "settings": {"region": "USA", "universe": "TOP3000", "delay": 1},
        "fields": ["f1"],
        "cases": [{"tag": "c1", "dataset": "d", "fields": ["f1"],
                   "expr": "rank(winsorize(ts_backfill(f1,120),std=4))", "note": "d · f1 · level"}],
        "target": {"sharpe_min": 1.2, "fitness_min": 0.7}}


def teardown_function(_):
    for p in (D, PRIOR):
        shutil.rmtree(p, ignore_errors=True)


def setup_function(_):
    """开跑前先清残留。

    2026-11-24 排查：整套跑时 test_reuse_index_requires_fitness 会看到 K1 已经在索引里，
    来源是上一轮 `wave_unittest_wave` 留下的完整记录（alpha OLD1 / fitness 1.2）。
    teardown 用的是 `ignore_errors=True`，Windows 上锁文件句柄没释放时 rmtree 会静默失败，
    残留就带进下一轮。先清一遍，测试才不依赖上一轮是否干净。
    """
    for p in (D, PRIOR):
        shutil.rmtree(p, ignore_errors=True)


def _setup(record: dict, reuse: bool = False):
    D.mkdir(parents=True, exist_ok=True)
    (D / "spec.json").write_text(json.dumps(SPEC, ensure_ascii=False), encoding="utf-8")
    entry = {"job": f"{TAG}-0000", "tag": "c1", "jobkey": "K1", "case": SPEC["cases"][0]}
    if reuse:
        entry["reused"] = True
        entry["reuse_from"] = {"batch": "wave_unittest_prior", "alpha": "OLD1",
                               "jobkey": "K1", "sharpe": 1.9, "fitness": 1.2}
    (D / "jobs.jsonl").write_text(json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8")
    (D / "results.jsonl").write_text(json.dumps(record, ensure_ascii=False) + "\n",
                                     encoding="utf-8")


def test_reuse_index_requires_fitness():
    """① 只有 Sharpe、缺 Fitness 的记录不得进入复用索引。"""
    PRIOR.mkdir(parents=True, exist_ok=True)
    (PRIOR / "jobs.jsonl").write_text(
        json.dumps({"job": "p-0000", "jobkey": "K1", "case": SPEC["cases"][0]}) + "\n",
        encoding="utf-8")
    (PRIOR / "results.jsonl").write_text(
        json.dumps({"job": "p-0000", "jobkey": "K1", "status": "OK",
                    "alpha": "HALF1", "sharpe": 1.9}) + "\n", encoding="utf-8")
    idx = wave._global_done_index()
    print("DBG K1 =", idx.get("K1"), "n=", len(idx))
    assert "K1" not in idx, "缺 Fitness 的记录不能算复用"


def test_reuse_index_accepts_complete_metrics():
    PRIOR.mkdir(parents=True, exist_ok=True)
    (PRIOR / "jobs.jsonl").write_text(
        json.dumps({"job": "p-0000", "jobkey": "K1", "case": SPEC["cases"][0]}) + "\n",
        encoding="utf-8")
    (PRIOR / "results.jsonl").write_text(
        json.dumps({"job": "p-0000", "jobkey": "K1", "status": "OK", "alpha": "OK1",
                    "sharpe": 1.9, "fitness": 1.2}) + "\n", encoding="utf-8")
    idx = wave._global_done_index()
    assert idx["K1"]["alpha"] == "OK1"


def test_seeds_include_reused():
    """② REUSED 达标也要进 seeds.json。"""
    _setup({"job": f"{TAG}-0000", "tag": "c1", "jobkey": "K1", "status": "REUSED",
            "alpha": "OLD1", "sharpe": 1.9, "fitness": 1.2,
            "reuse_from": {"batch": "wave_unittest_prior", "alpha": "OLD1",
                           "jobkey": "K1", "sharpe": 1.9, "fitness": 1.2}}, reuse=True)
    wave._export_seeds(D, SPEC, 1.0)
    seeds = json.loads((D / "seeds.json").read_text(encoding="utf-8"))
    assert any(s.get("alpha") == "OLD1" for s in seeds), "复用种子必须收录"


def test_reused_without_evidence_not_in_seeds():
    _setup({"job": f"{TAG}-0000", "tag": "c1", "jobkey": "K1", "status": "REUSED",
            "alpha": "OLD1", "sharpe": 1.9, "fitness": 1.2, "reuse_from": {}}, reuse=True)
    wave._export_seeds(D, SPEC, 1.0)
    seeds = json.loads((D / "seeds.json").read_text(encoding="utf-8"))
    assert not seeds


def test_export_failure_still_releases_lock(monkeypatch, tmp_path):
    """③ 导出抛异常时锁仍释放。"""
    _setup({"job": f"{TAG}-0000", "tag": "c1", "jobkey": "K1", "status": "REUSED",
            "alpha": "OLD1", "sharpe": 1.9, "fitness": 1.2,
            "reuse_from": {"batch": "wave_unittest_prior", "alpha": "OLD1",
                           "jobkey": "K1", "sharpe": 1.9, "fitness": 1.2}}, reuse=True)

    class StubClient:
        def login(self):
            return None

        def _request(self, *a, **k):
            raise RuntimeError("不应被调用")

        def get(self, *a, **k):
            raise RuntimeError("不应被调用")

    def boom(*a, **k):
        raise ValueError("导出故意失败")

    monkeypatch.setattr(wave, "BrainClient", lambda *a, **k: StubClient())
    monkeypatch.setattr(wave, "_export_seeds", boom)
    lock_path = tmp_path / "wave.lock"
    lock_type = wave.EngineLock
    monkeypatch.setattr(wave, "EngineLock", lambda *a, **k: lock_type(lock_path))
    monkeypatch.setattr(wave.state, "event", lambda *a, **k: None)
    monkeypatch.setattr(wave.state, "set_state", lambda *a, **k: None)

    args = argparse.Namespace(tag=TAG, workers=1, batch=2, wait=1, poll=1, resume=False)
    rc = wave.cmd_run(args)
    assert rc == 0
    assert not lock_path.exists(), "导出失败后锁必须已释放"
