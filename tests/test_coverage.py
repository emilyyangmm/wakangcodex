# -*- coding: utf-8 -*-
"""覆盖报告验收：三个判断（有结果 / 跑完 / 可以下结论）必须彼此独立。

关键验收（Codex 口径）
    - Twitter 旧快照：有有效结果的字段 1/5，完整完成 0/5，
      结论必须是「覆盖未完成」，不能出现「未发现一阶种子」。
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import coverage  # noqa: E402

TAG = "unittest_cov"
D = ROOT / "30_runs" / f"wave_{TAG}"


def _write(valid_map: dict[str, bool], fields=("f1", "f2")):
    """构造 spec/jobs/results：valid_map 决定哪些作业有完整指标。"""
    D.mkdir(parents=True, exist_ok=True)
    spec = {
        "tag": TAG, "research_id": "R_TEST", "region": "USA", "universe": "TOP3000",
        "settings": {"region": "USA", "universe": "TOP3000", "delay": 1, "decay": 4},
        "fields": list(fields), "cases": [],
    }
    jobs, results = [], []
    i = 0
    for f in fields:
        for mech in ("level", "delta5"):
            i += 1
            case = {"tag": f"c{i}", "dataset": "ds", "fields": [f],
                    "expr": f"{mech}(winsorize(ts_backfill({f},120),std=4))",
                    "note": f"ds · {f} · {mech}"}
            spec["cases"].append(case)
            job = f"{TAG}-{i:04d}"
            jobs.append({"job": job, "tag": case["tag"], "jobkey": f"key{i}", "case": case})
            if valid_map.get(job):
                results.append({"job": job, "tag": case["tag"], "jobkey": f"key{i}",
                                "status": "OK", "alpha": f"A{i}",
                                "sharpe": 1.5, "fitness": 1.1, "turnover": 0.2})
            elif valid_map.get(job) is False:
                results.append({"job": job, "tag": case["tag"], "jobkey": f"key{i}",
                                "status": "NO_ALPHA", "alpha": None})
    (D / "spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (D / "jobs.jsonl").write_text(
        "\n".join(json.dumps(j, ensure_ascii=False) for j in jobs), encoding="utf-8")
    (D / "results.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in results), encoding="utf-8")


def teardown_function(_):
    shutil.rmtree(D, ignore_errors=True)


def test_partial_coverage_is_not_concludable():
    """只有部分作业有结果 → 有结果=True，跑完=False，可下结论=False。"""
    _write({f"{TAG}-0001": True})          # 2 个字段 × 2 机制 = 4 条，只有 1 条有效
    rep = coverage.analyze(TAG)
    assert rep["HAS_RESULTS"] is True
    assert rep["COMPLETE"] is False
    assert rep["CONCLUDABLE"] is False
    assert rep["conclusion"].startswith("覆盖未完成")
    assert "未发现种子" not in rep["conclusion"]


def test_single_field_touched_is_one_of_five_style():
    """同字段多表达式命中，只能算该字段已触达，不能算该字段完成。"""
    _write({f"{TAG}-0001": True, f"{TAG}-0002": True})   # f1 的 2 条都有效
    rep = coverage.analyze(TAG)
    assert rep["fields_touched"] == 1
    assert rep["fields_complete"] == 1
    assert rep["fields_planned"] == 2
    assert rep["COMPLETE"] is False


def test_full_coverage_is_concludable():
    """清单内全部作业都有完整指标 → 三个判断全 True，才允许说未发现种子。"""
    _write({f"{TAG}-{i:04d}": True for i in range(1, 5)})
    rep = coverage.analyze(TAG)
    assert rep["HAS_RESULTS"] and rep["COMPLETE"] and rep["CONCLUDABLE"]
    assert "可下结论" in rep["conclusion"]


def test_retryable_failure_blocks_conclusion():
    """全部有结果但有可重试失败 → 不可下结论。"""
    _write({f"{TAG}-0001": True, f"{TAG}-0002": True,
            f"{TAG}-0003": True, f"{TAG}-0004": False})
    rep = coverage.analyze(TAG)
    assert rep["COMPLETE"] is False
    assert rep["CONCLUDABLE"] is False
    assert rep["retry"] >= 1


def _write_reuse(fields=("f1", "f2"), reuse_evidence=True):
    """计划 2 字段：f1 的作业被复用（不入队投递），f2 的新跑出强种子。"""
    D.mkdir(parents=True, exist_ok=True)
    spec = {"tag": TAG, "research_id": "R_TEST", "region": "USA",
            "universe": "TOP3000",
            "settings": {"region": "USA", "universe": "TOP3000", "delay": 1,
                         "decay": 4},
            "fields": list(fields),
            "target": {"sharpe_min": 1.2, "fitness_min": 0.7},
            "cases": []}
    jobs, results = [], []
    i = 0
    for f in fields:
        i += 1
        case = {"tag": f"c{i}", "dataset": "ds", "fields": [f],
                "expr": f"rank(winsorize(ts_backfill({f},120),std=4))",
                "note": f"ds · {f} · level"}
        spec["cases"].append(case)
        job = f"{TAG}-{i:04d}"
        entry = {"job": job, "tag": case["tag"], "jobkey": f"key{i}", "case": case}
        if f == "f1":
            entry["reused"] = True
            src = ({"batch": "wave_old", "alpha": "OLD1", "sharpe": 1.5,
                    "fitness": 1.1, "jobkey": "key1"} if reuse_evidence
                   else {"batch": None, "alpha": None, "key": None})
            entry["reuse_from"] = src
            results.append({"job": job, "tag": case["tag"], "jobkey": "key1",
                            "status": "REUSED", "alpha": src.get("alpha"),
                            "sharpe": src.get("sharpe"), "fitness": src.get("fitness"),
                            "reuse_from": src})
        else:
            results.append({"job": job, "tag": case["tag"], "jobkey": f"key{i}",
                            "status": "OK", "alpha": f"A{i}",
                            "sharpe": 2.0, "fitness": 1.4, "turnover": 0.2})
        jobs.append(entry)
    (D / "spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    (D / "jobs.jsonl").write_text(
        "\n".join(json.dumps(j, ensure_ascii=False) for j in jobs), encoding="utf-8")
    (D / "results.jsonl").write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in results), encoding="utf-8")



def test_dedup_keeps_denominator_and_counts_complete():
    """回归①：计划 2 条、1 复用 1 新跑 → 分母仍是 2，且复用证据齐全时计完成。"""
    _write_reuse(reuse_evidence=True)
    rep = coverage.analyze(TAG)
    assert rep["fields_planned"] == 2, "去重不得改动分母"
    assert rep["exprs_planned"] == 2
    assert rep["fields_complete"] == 2
    assert rep["COMPLETE"] is True
    assert rep["CONCLUDABLE"] is True



def test_reuse_without_evidence_is_not_complete():
    """回归①b：复用缺证据（无源批次/Alpha/作业键）→ 不计完成。"""
    _write_reuse(reuse_evidence=False)
    rep = coverage.analyze(TAG)
    assert rep["fields_planned"] == 2
    assert rep["COMPLETE"] is False
    assert rep["CONCLUDABLE"] is False



def test_complete_with_seed_does_not_say_no_seed():
    """回归②：覆盖完成但有强种子（2.0/1.4 ≥ 1.2/0.7）→ 不得输出「未发现种子」。"""
    _write_reuse(reuse_evidence=True)
    rep = coverage.analyze(TAG)
    assert rep["CONCLUDABLE"] is True
    assert rep["seeds_pos"] >= 1
    assert "未发现种子" not in rep["conclusion"]
    assert "发现种子" in rep["conclusion"]
