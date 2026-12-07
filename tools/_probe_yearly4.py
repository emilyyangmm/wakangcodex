# -*- coding: utf-8 -*-
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib")):
    sys.path.insert(0, p)
os.chdir(ROOT)
from lib.brain_client import BrainClient  # noqa: E402
BRAIN = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
r = c._request("GET", "%s/alphas/3qGMP7NP/recordsets/yearly-stats" % BRAIN)
j = r.json()
names = [p["name"] for p in j["schema"]["properties"]]
print("列:", names)
for rec in j["records"]:
    print(dict(zip(names, rec)))
