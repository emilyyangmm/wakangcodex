# -*- coding: utf-8 -*-
"""只读：看 HKG / IND 已提交 alpha 的 checks 结构，确认 REQUIRED_CHECKS 有没有缺项。"""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "lib"))
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402

REQ = ("LOW_SHARPE", "LOW_FITNESS", "LOW_TURNOVER", "HIGH_TURNOVER",
       "CONCENTRATED_WEIGHT", "LOW_SUB_UNIVERSE_SHARPE")

TARGETS = {"HKG": ["ZYmpXAKn", "rKedmOo9", "88PP3pZz"],
           "IND": ["kqa12wMk", "GrW21Jj0", "O0AdpjwJ"],
           "DEU": ["e7bJK56J"], "GBR": ["A10rrAne"], "KOR": ["MP1eYPkn"]}

c = BrainClient(); c.login()
print("登录 OK\n")
for reg, ids in TARGETS.items():
    for aid in ids:
        try:
            d = c.get_alpha_details(aid)
        except Exception as e:
            print(reg, aid, "ERR", e); continue
        isd = d.get("is") or {}
        checks = isd.get("checks") or []
        names = [x.get("name") for x in checks]
        missing = [n for n in REQ if n not in names]
        print(f"[{reg}] {aid} sh={isd.get('sharpe')} fit={isd.get('fitness')} "
              f"tvr={isd.get('turnover')} margin={isd.get('margin')}")
        print(f"   缺必需项: {missing if missing else '无'}")
        for x in checks:
            if x.get("name") in REQ or x.get("name") in ("SELF_CORRELATION", "PROD_CORRELATION"):
                print(f"     {x['name']:<26} {str(x.get('result')):<9} value={x.get('value')} limit={x.get('limit')}")
        print()
