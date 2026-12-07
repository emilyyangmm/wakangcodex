# -*- coding: utf-8 -*-
"""通过面板自己的 HTTP 接口启动守护（等价于点「启动」按钮），避免手工 Popen 起第二个 worker。"""
import re
import sys

import requests

BASE = "http://127.0.0.1:8766"
page = requests.get(BASE + "/", timeout=15).text
m = re.search(r'__TOKEN__|"([A-Za-z0-9_\-]{20,})"', page)
tokens = re.findall(r"[A-Za-z0-9_\-]{24}", page)
if not tokens:
    sys.exit("页面里找不到面板令牌")
token = tokens[0]
r = requests.post(BASE + "/api/control", json={"action": sys.argv[1] if len(sys.argv) > 1 else "start",
                                              "slots": 6},
                  headers={"X-Panel-Token": token}, timeout=60)
print(r.status_code, r.text[:300])
