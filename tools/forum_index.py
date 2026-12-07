# -*- coding: utf-8 -*-
"""把已抓取的论坛帖子建成 SQLite 全文索引，并提供命令行搜索。

为什么这么做
    论坛在 Cloudflare 后面，免登录抓取做不到（论坛公认的绕法是"开真浏览器手动登录"）。
    但 MCP 的价值不在登录，而在**本地可检索**。
    所以我们把抓下来的 JSON 灌进 SQLite FTS5，之后搜索完全离线、不需要 cookie。

用法
    python tools/forum_index.py --build            # 建/重建索引
    python tools/forum_index.py --q "模板 ARC"      # 搜索
    python tools/forum_index.py --q "AMER Sharpe" --n 10
    python tools/forum_index.py --show 43499065604247   # 看某帖全文

数据来源
    30_runs/forum_allposts.json（由 forum_fetch / 批量抓取脚本生成）
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "30_runs" / "forum_allposts.json"
DB = ROOT / "30_runs" / "forum.sqlite"


def clean(s: str) -> str:
    s = re.sub(r"<script.*?</script>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</(p|div|li|h\d|pre|tr)>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def build() -> int:
    if not SRC.exists():
        sys.exit(f"缺少 {SRC}")
    posts = json.loads(SRC.read_text(encoding="utf-8"))
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE posts (
        id TEXT PRIMARY KEY, title TEXT, created TEXT, author TEXT, body TEXT,
        url TEXT)""")
    con.execute("CREATE VIRTUAL TABLE fts USING fts5(id, title, body, tokenize='unicode61')")
    n = 0
    for p in posts:
        pid = str(p.get("id"))
        title = clean(p.get("title") or "")
        body = clean(p.get("details") or "")
        created = (p.get("created_at") or "")[:10]
        author = str(p.get("author_id") or "")
        url = f"https://support.worldquantbrain.com/hc/zh-cn/community/posts/{pid}"
        con.execute("INSERT OR REPLACE INTO posts VALUES (?,?,?,?,?,?)",
                    (pid, title, created, author, body, url))
        con.execute("INSERT INTO fts VALUES (?,?,?)", (pid, title, body))
        n += 1
    con.commit(); con.close()
    print(f"索引完成：{n} 帖 → {DB} ({DB.stat().st_size/1024/1024:.1f} MB)")
    return 0


def search(q: str, n: int) -> int:
    if not DB.exists():
        sys.exit("还没有索引，先跑 --build")
    con = sqlite3.connect(DB)
    try:
        rows = con.execute("""
            SELECT p.id, p.created, p.title,
                   snippet(fts, 2, '<<', '>>', '…', 18)
            FROM fts JOIN posts p ON p.id = fts.id
            WHERE fts MATCH ? ORDER BY rank LIMIT ?
        """, (q, n)).fetchall()
    except sqlite3.OperationalError as e:
        print("查询语法问题（FTS5）：", e)
        return 1
    if not rows:
        print("无结果。提示：FTS5 对中文分词较弱，建议用 2~4 字关键词，或多个词用空格并列。")
        return 0
    for pid, created, title, snip in rows:
        print(f"\n[{created}] {pid}  {title[:70]}")
        print("   ", snip.replace("\n", " ")[:220])
    print(f"\n共 {len(rows)} 条")
    return 0


def show(pid: str) -> int:
    if not DB.exists():
        sys.exit("还没有索引，先跑 --build")
    con = sqlite3.connect(DB)
    r = con.execute("SELECT title, created, url, body FROM posts WHERE id=?", (pid,)).fetchone()
    if not r:
        print("找不到该帖")
        return 1
    print(f"{r[0]}\n{r[1]}  {r[2]}\n{'='*70}\n{r[3]}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--q", default=None)
    ap.add_argument("--n", type=int, default=8)
    ap.add_argument("--show", default=None)
    a = ap.parse_args()
    if a.build:
        return build()
    if a.show:
        return show(a.show)
    if a.q:
        return search(a.q, a.n)
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
