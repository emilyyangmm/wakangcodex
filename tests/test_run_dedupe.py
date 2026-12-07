# -*- coding: utf-8 -*-
"""run.py 预检的「历史批次去重」验收。

背景（2026-11-28 用户 P1）：
    实测 wave 批次重复投了 1781 条模拟（占可判定 9.39%），集中在
    newds1×sweet_usa 680、ac2×ac_quick 300、ac3×ac_quick 300 三对，
    全部 `allow_same_expr=True`。

    根因不是「对账重投」，而是**选批次时没和历史比**：原预检只联网比对
    `order=-dateSubmitted` 的前 100 条（都是已提交的），而未提交的批次 alpha
    根本不在那一页里。

    修法：预检里先用本地 `30_runs/wave_*/jobs.jsonl` + `20_batches/*.json`
    还原历史作业键，同键即拦；确实要重跑得显式 `allow_repeat: true`。
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))


def _load_run():
    """按路径加载 tools/run.py（不能直接 import run，会和 pytest 的 run 撞名）。"""
    spec = importlib.util.spec_from_file_location("brain_run", ROOT / "tools" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


EXPR = "group_rank(ts_delta(winsorize(ts_backfill(close,120),std=4),5),subindustry)"
BASE = {"instrumentType": "EQUITY", "region": "USA", "universe": "TOP3000",
        "delay": 1, "decay": 8, "neutralization": "SUBINDUSTRY", "truncation": 0.08,
        "startDate": "2014-01-01", "endDate": "2023-12-31", "simulationMode": "QUICK"}


def _write_batch(root: Path, tag: str, expr: str, settings: dict, job: str = "j1"):
    (root / "20_batches").mkdir(parents=True, exist_ok=True)
    (root / "20_batches" / f"{tag}.json").write_text(json.dumps({
        "tag": tag, "region": "USA", "universe": "TOP3000", "delay": 1,
        "fields": ["close"], "settings": settings,
        "cases": [{"tag": "q1", "expr": expr}],
    }, ensure_ascii=False), encoding="utf-8")

    d = root / "30_runs" / f"wave_{tag}"
    d.mkdir(parents=True, exist_ok=True)
    # 注意：case.settings 故意只写 simulationMode —— 模拟真实 jobs.jsonl 的残缺
    (d / "jobs.jsonl").write_text(json.dumps({
        "job": job, "case": {"tag": "q1", "expr": expr,
                             "settings": {"simulationMode": settings.get("simulationMode")}},
    }, ensure_ascii=False) + "\n", encoding="utf-8")


def test_history_keys_merges_batch_settings(tmp_path, monkeypatch):
    """jobs.jsonl 里 settings 残缺时，必须靠 20_batches/<tag>.json 补齐才能算对键。

    如果不补，decay=8 和 decay=16 会算出同一个键（因为 case.settings 里都没有 decay）。
    """
    run = _load_run()
    monkeypatch.setattr(run, "ROOT", tmp_path)

    _write_batch(tmp_path, "old", EXPR, BASE)

    hist = run.history_keys()
    assert len(hist) == 1, f"应还原出 1 个历史键，实际 {len(hist)}"
    assert list(hist.values())[0].startswith("old/")

    # 同一表达式、同一 settings → 必须命中
    spec = {"tag": "new", "region": "USA", "universe": "TOP3000", "delay": 1,
            "settings": BASE, "fields": ["close"]}
    k = run.key_of_case(spec, {"tag": "q1", "expr": EXPR})
    assert k in hist, "同 settings + 同表达式必须命中历史键"

    # 只换 decay → 是不同模拟，不能命中
    spec2 = json.loads(json.dumps(spec))
    spec2["settings"]["decay"] = 16
    k2 = run.key_of_case(spec2, {"tag": "q1", "expr": EXPR})
    assert k2 not in hist, "decay 不同是不同 payload，不能当重复"


def test_history_keys_excludes_own_tag(tmp_path, monkeypatch):
    """重跑同一个批次时，不能把自己上一轮的记录当成历史重复。"""
    run = _load_run()
    monkeypatch.setattr(run, "ROOT", tmp_path)
    _write_batch(tmp_path, "same", EXPR, BASE)

    assert run.history_keys(exclude_tag="same") == {}, "自己那批必须排除"
    assert len(run.history_keys(exclude_tag="other")) == 1


def test_preflight_blocks_duplicate_against_history(monkeypatch):
    """端到端：新批次里有历史同键的 case ⇒ 预检必须报错拦下（allow_repeat 才放行）。

    这里把 history_keys 换成固定的一份（前面两个测试已单独验过它扫得对），
    这样不用为了跑 preflight 去伪造整个 foundation/ 数据目录。
    """
    run = _load_run()

    spec = {"tag": "new", "region": "USA", "universe": "TOP3000", "delay": 1,
            "fields": ["close"], "strict_single_dataset": False,
            "settings": dict(BASE), "cases": [{"tag": "q1", "expr": EXPR}]}
    k = run.key_of_case(spec, spec["cases"][0])
    assert k, "测试表达式必须能算出键"
    monkeypatch.setattr(run, "history_keys", lambda exclude_tag="": {k: "old/j1"})

    errs, info = run.preflight(spec, check_dedupe=False)
    assert info["history_dups"] == 1, info
    assert any("历史批次完全相同" in e for e in errs), errs

    # 显式 allow_repeat 时降级成警告，不再拦
    spec2 = dict(spec, allow_repeat=True)
    errs2, info2 = run.preflight(spec2, check_dedupe=False)
    assert info2["history_dups"] == 1
    assert not any("历史批次完全相同" in e for e in errs2), errs2
    assert any("allow_repeat" in w for w in info2["warns"]), info2["warns"]
