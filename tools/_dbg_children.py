# -*- coding: utf-8 -*-
import sys, json
sys.path.insert(0, "lib")
from brain_client import BrainClient

c = BrainClient(); c.login()
sim = sys.argv[1] if len(sys.argv) > 1 else "1SSR6xcCP52n93KPpZqV8oy"
for url in [
    f"https://api.worldquantbrain.com/simulations/{sim}",
    f"https://api.worldquantbrain.com/simulations/{sim}/children",
]:
    r = c.get(url)
    print("==", url, r.status_code)
    print(r.text[:1500])
    print()
