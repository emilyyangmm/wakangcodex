# -*- coding: utf-8 -*-
"""联网查重（只读版）三态测试：hit / absent / unverified。

验收：三种状态都只做提示，不改队列、分母和完成状态。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import platform_check as pc  # noqa: E402


class FakeResp:
    def __init__(self, status, results):
        self.status_code = status
        self._results = results

    def json(self):
        return {"results": self._results}


class FakeClient:
    """按页返回预设结果。"""

    def __init__(self, pages):
        self.pages = pages
        self.calls = 0

    def get(self, url):
        i = self.calls
        self.calls += 1
        if i >= len(self.pages):
            return FakeResp(200, [])
        return FakeResp(200, self.pages[i])


def _alpha(aid, code, settings):
    return {"id": aid, "regular": {"code": code}, "settings": settings,
            "is": {"sharpe": 1.9, "fitness": 1.2}}


def test_hit_reports_alpha_and_scope():
    code = "rank(winsorize(ts_backfill(f1,120),std=4))"
    settings = {"region": "USA", "universe": "TOP3000", "delay": 1}
    key = pc.job_key(code, settings, "REGULAR")
    client = FakeClient([[_alpha("A123", code, settings)]])
    hints = pc.lookup(client, {key}, days=30, max_pages=5)
    assert hints[key]["state"] == "hit"
    assert hints[key]["alpha"] == "A123"
    assert hints[key]["pages"] == 1 and hints[key]["days"] == 30
    assert "A123" in pc.format_line(key, hints[key])


def test_whitespace_only_diff_still_hits():
    """平台表达式与本地仅空白不同 → 仍判命中（键相同）。"""
    code_local = "rank( winsorize(ts_backfill(f1,120),std=4) )"
    code_platform = "rank(winsorize(ts_backfill(f1,120),std=4))"
    settings = {"region": "USA"}
    key = pc.job_key(code_local, settings, "REGULAR")
    client = FakeClient([[_alpha("A1", code_platform, settings)]])
    hints = pc.lookup(client, {key}, days=7, max_pages=3)
    assert hints[key]["state"] == "hit"


def test_absent_reports_window():
    client = FakeClient([[]])                     # 首页空 → 走到窗口尽头
    hints = pc.lookup(client, {"K_NONE"}, days=14, max_pages=5)
    info = hints["K_NONE"]
    assert info["state"] == "absent"
    assert info["days"] == 14
    assert "未命中" in info["reason"]


def test_query_error_marks_unverified():
    class Broken:
        def get(self, url):
            raise ConnectionError("network down")

    hints = pc.lookup(Broken(), {"K1"}, days=30, max_pages=5)
    assert hints["K1"]["state"] == "unverified"
    assert "未核验" in pc.format_line("K1", hints["K1"])


def test_incomplete_window_marks_unverified():
    """翻满 max_pages 仍未到窗口尽头 → 未核验（不能当不存在）。"""
    full_page = [_alpha(f"A{i}", f"rank(f{i})", {"region": "USA"}) for i in range(100)]
    client = FakeClient([full_page, full_page])
    hints = pc.lookup(client, {"K_MISS"}, days=30, max_pages=2)
    assert hints["K_MISS"]["state"] == "unverified"
    assert "窗口未走完" in hints["K_MISS"]["reason"]


def test_summarize_counts():
    hints = {"a": {"state": "hit"}, "b": {"state": "absent"},
             "c": {"state": "unverified"}}
    s = pc.summarize(hints)
    assert s == {"hit": 1, "absent": 1, "unverified": 1}
