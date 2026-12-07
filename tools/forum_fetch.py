# -*- coding: utf-8 -*-
"""抓 BRAIN 顾问论坛（Zendesk）的帖子 —— 需要登录 cookie。

为什么需要 cookie
    论坛是「顾问专属」，未登录访问会被重定向循环 + API 返回 401。
    Zendesk 的会话 cookie 叫 `_zendesk_shared_session`（可能还有 `_zendesk_session`）。

准备
    1. 浏览器登录 https://support.worldquantbrain.com
    2. F12 → Application → Cookies → support.worldquantbrain.com
    3. 复制 `_zendesk_shared_session` 的 Value
    4. 写进 `brain-lab/.forum_cookie`（纯文本，只放这一串；**不要提交到版本库**）

用法
    python tools/forum_fetch.py --topic 18910956638743
    python tools/forum_fetch.py --topic 18910956638743 --out 30_runs/forum_topic.json

注意
    cookie 会过期（通常几周）。401 时重新取一次即可。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
COOKIE_FILE = ROOT / ".forum_cookie"
BASE = "https://support.worldquantbrain.com"


def load_cookie() -> str:
    if not COOKIE_FILE.exists():
        sys.exit(f"缺少 {COOKIE_FILE}：请把 `_zendesk_shared_session` 的值写进去")
    v = COOKIE_FILE.read_text(encoding="utf-8").strip()
    if not v:
        sys.exit("cookie 文件为空")
    return v


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", required=True, help="topic id（URL 末尾那串数字）")
    ap.add_argument("--out", default="30_runs/forum_topic.json")
    a = ap.parse_args()

    token = load_cookie()
    # 支持两种写法：整条 "name=value"，或只给 value（默认按 _help_center_session）
    if "=" in token and ";" not in token:
        n, v = token.split("=", 1)
        cookies = {n.strip(): v.strip()}
    elif ";" in token:
        cookies = {}
        for part in token.split(";"):
            if "=" in part:
                n, v = part.split("=", 1)
                cookies[n.strip()] = v.strip()
    else:
        cookies = {"_help_center_session": token}
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}

    url = f"{BASE}/api/v2/community/topics/{a.topic}/posts.json"
    r = requests.get(url, cookies=cookies, headers=headers, timeout=30)
    print(f"GET {url} → HTTP {r.status_code}")
    if r.status_code == 401:
        print("  401：cookie 失效或名字不对。重新从浏览器取 `_zendesk_shared_session`。")
        return 2
    if r.status_code != 200:
        print("  body:", r.text[:200])
        return 1

    data = r.json()
    posts = data.get("posts", [])
    print(f"帖子数: {len(posts)}")

    out = []
    for p in posts:
        rec = {
            "id": p.get("id"),
            "title": p.get("title"),
            "created_at": p.get("created_at"),
            "author": (p.get("author_id")),
            "body": p.get("details") or p.get("body"),
        }
        out.append(rec)
        title = (rec["title"] or "")[:60]
        print(f"  [{rec['created_at'][:10] if rec['created_at'] else '?'}] {title}")

    p_out = ROOT / a.out
    p_out.parent.mkdir(parents=True, exist_ok=True)
    p_out.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"→ {p_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
