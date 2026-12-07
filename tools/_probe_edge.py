# -*- coding: utf-8 -*-
"""只读：算「换手贴着 theme 边界」那几条的 SC 与互相关，判断值不值得调进 15~30%。"""
import itertools, json, os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "lib"), str(ROOT / "tools")):
    sys.path.insert(0, p)
os.chdir(ROOT)
import local_corr as LC  # noqa: E402
from lib.brain_client import BrainClient  # noqa: E402

# 贴下沿(14~15%) 与 超上沿(30~31%)
EDGE = ["9qGLoK1d", "WjY6O90G", "kq87LRKg", "pwWXN9Nq"]
ANCHOR = ["QPW1NVVM", "RR537a5b"]

c = BrainClient(); c.login()
rets = {}
for a in EDGE + ANCHOR:
    s = LC.fetch_pnl(c, a, timeout=120)
    if s:
        rets[a] = LC.to_returns(s)
    print("  %-9s %s" % (a, "OK" if s else "失败"))

meta = LC.refresh_submitted(c, max_age=0, path=ROOT / "30_runs" / "_submitted_meta.json")
store = LC.PnlStore(ROOT / "30_runs" / "smart_usa_d1_sweet" / "_pnl_cache.json")

print("\n对已提交池的本地 SC + 与两条主推的相关:")
for a in EDGE:
    if a not in rets:
        continue
    res = LC.local_sc(rets[a], meta, store, "USA", top=3)
    cors = {b: LC.corr(rets[a], rets[b]) for b in ANCHOR if b in rets}
    print("  %-9s SC=%.4f  与QPW1NVVM=%s  与RR537a5b=%s" % (
        a, res.get("max") or 0,
        ("%.3f" % cors["QPW1NVVM"]) if cors.get("QPW1NVVM") is not None else "-",
        ("%.3f" % cors["RR537a5b"]) if cors.get("RR537a5b") is not None else "-"))
    print("       top:", res.get("top"))

print("\n贴边四条彼此相关:")
for x, y in itertools.combinations([a for a in EDGE if a in rets], 2):
    r = LC.corr(rets[x], rets[y])
    if r is not None:
        print("  %-9s x %-9s %.4f" % (x, y, r))
