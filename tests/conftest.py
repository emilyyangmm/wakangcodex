# -*- coding: utf-8 -*-
"""pytest 夹具：把 tmp_path 换到工作区内自管目录。

原因
    DSH 文件沙箱会对新建目录收紧 ACL，pytest 默认在系统 Temp（或 basetemp）下建目录后
    自己读不回来，报 PermissionError: 拒绝访问。这里用工作区内、由本夹具创建的目录，
    每个测试一个唯一子目录，绕开该限制。
"""
from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "30_runs" / "_test_tmp"


@pytest.fixture()
def tmp_path() -> Path:
    BASE.mkdir(parents=True, exist_ok=True)
    d = BASE / f"t_{uuid.uuid4().hex[:12]}"
    d.mkdir(parents=True, exist_ok=True)
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)
