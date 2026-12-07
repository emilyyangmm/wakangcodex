# -*- coding: utf-8 -*-
"""解析本地保存的论坛 HTML（浏览器 Ctrl+S 存的），抽成纯文本楼层。

为什么要这样
    论坛在 Cloudflare 后面（403 Just a moment...），非浏览器请求一律被拦；
    `.forum_cookie` 里的 `_help_center_session` 对 HTML 也过不了 Cloudflare。
    所以让用户保存页面，本地解析最可靠。

用法
    python tools/forum_parse.py 30_runs/forum/topic.html
    python tools/forum_parse.py 30_runs/forum/topic.html --out 30_runs/forum/topic.txt

输出
    - 控制台打印每层楼（作者 / 时间 / 正文前 200 字）
    - 落盘全文，便于 grep 关键词
"""
from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path


def strip_tags(s: str) -> str:
    s = re.sub(r"<script.*?</script>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</p>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("html_file")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    p = Path(a.html_file)
    if not p.exists():
        sys.exit(f"文件不存在: {p}")
    raw = p.read_text(encoding="utf-8", errors="ignore")

    # Zendesk 社区帖子的正文容器（兼容几种 class 命名）
    blocks = re.findall(
        r'<div[^>]+class="[^"]*(?:comment-body|post-body|article-body|content-body)[^"]*"[^>]*>(.*?)</div>',
        raw, flags=re.S | re.I)
    if not blocks:
        # 退化：整页转文本
        text = strip_tags(raw)
        blocks = [text]

    lines = []
    for i, b in enumerate(blocks, 1):
        t = strip_tags(b)
        if not t:
            continue
        lines.append(f"===== 楼层 {i} =====")
        lines.append(t)
        lines.append("")
        head = t.replace("\n", " ")[:200]
        print(f"[{i}] {head}")

    body = "\n".join(lines)
    print(f"\n共 {len(blocks)} 个正文块，{len(body)} 字符")
    out = Path(a.out) if a.out else p.with_suffix(".txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body, encoding="utf-8")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
