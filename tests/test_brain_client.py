# -*- coding: utf-8 -*-
"""brain_client 单条接口的回归测试。

为什么单独建这个文件：
    `get_alpha_yearly_stats` 曾经打的是 `/alphas/{id}/yearly-stats` —— 这个路径
    **不存在**，平台一律 404，于是所有调用方拿到的都是 `[]`。后果是「最近两年某年
    Sharpe ≤ 0」（TAIL_DEAD）这个否决项在自动链路上**从来没真正验过**，
    而且因为返回空列表不报错，谁都发现不了。

    2026-11-28 实测：真路径是 `/recordsets/yearly-stats`，返回
    `{"schema": {...}, "records": [[...]]}`，列名在 schema 里，必须按 schema 展开。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

from brain_client import BrainClient  # noqa: E402


class _Resp:
    def __init__(self, status=200, payload=None, text=None):
        self.status_code = status
        self._payload = payload
        self.text = text if text is not None else (
            "" if payload is None else __import__("json").dumps(payload))

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


def test_yearly_stats_parses_records_by_schema(monkeypatch):
    """必须打到 /recordsets/ 路径，并按 schema 把 records 展开成 dict。"""
    seen = []

    def fake_get(self, url, params=None, retries=4):
        seen.append(url)
        return _Resp(payload={
            "schema": {"properties": [
                {"name": "year"}, {"name": "sharpe"}, {"name": "fitness"},
            ]},
            "records": [["2014", 2.52, 1.47], ["2015", -0.3, 0.1]],
        })

    monkeypatch.setattr(BrainClient, "get", fake_get)
    c = BrainClient.__new__(BrainClient)          # 不登录，只测解析
    rows = c.get_alpha_yearly_stats("ABC123")

    assert seen and seen[0].endswith("/alphas/ABC123/recordsets/yearly-stats"), seen
    assert rows == [{"year": 2014, "sharpe": 2.52, "fitness": 1.47},
                    {"year": 2015, "sharpe": -0.3, "fitness": 0.1}], rows
    assert rows[-1]["sharpe"] <= 0, "尾部死要能被下游看见"


def test_yearly_stats_handles_empty_body(monkeypatch):
    """200 + 空 body = 平台还在算，要返回 []，不能抛 JSONDecodeError。"""
    monkeypatch.setattr(BrainClient, "get",
                        lambda self, url, params=None, retries=4: _Resp(payload=None, text=""))
    c = BrainClient.__new__(BrainClient)
    assert c.get_alpha_yearly_stats("ABC123") == []


def test_yearly_stats_handles_404(monkeypatch):
    monkeypatch.setattr(BrainClient, "get",
                        lambda self, url, params=None, retries=4: _Resp(status=404, payload=None))
    c = BrainClient.__new__(BrainClient)
    assert c.get_alpha_yearly_stats("ABC123") == []
