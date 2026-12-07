# -*- coding: utf-8 -*-
"""只读：打印 alpha 的表达式与完整 settings。"""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
c = BrainClient(); c.login()
for aid in sys.argv[1:]:
    d = c.get_alpha_details(aid)
    print("="*80); print(aid, "|", d.get("status"), "|", d.get("type"))
    reg = d.get("regular") or {}
    print("EXPR:", reg.get("code"))
    print("desc:", (reg.get("description") or "")[:200])
    s = d.get("settings") or {}
    print("SETTINGS:", json.dumps({k: s.get(k) for k in
          ("region","universe","delay","decay","neutralization","truncation",
           "pasteurization","unitHandling","nanHandling","maxTrade","startDate","endDate")}, ensure_ascii=False))
    cls = d.get("classifications") or []
    print("classifications:", json.dumps(cls, ensure_ascii=False))
    print("dateCreated:", d.get("dateCreated"), "| name:", d.get("name"))
