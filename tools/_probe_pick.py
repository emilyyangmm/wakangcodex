# -*- coding: utf-8 -*-
"""只读：给 theme 候选算 (a) 跨族两两相关 (b) 对已提交池的本地 SC。

目的：回答「能不能交第二条」。同族相关 0.6~0.99 说明只能交 1 条；
跨族若也高，就只剩 1 条机会。
"""
import itertools, json, os, sys
from pathlib import Path
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib"), os.path.join(ROOT, "tools")):
    sys.path.insert(0, p)
os.chdir(ROOT)
import local_corr as LC  # noqa: E402
from lib.brain_client import BrainClient  # noqa: E402

DL = ["QPW1NVVM", "3qGMP7NP", "9qGzXq9o", "pwWqxglx"]
IV = ["RR537a5b", "9qGvjKq9", "WjYqbknj", "LL8P2Wj6", "N1KwbKVo"]

c = BrainClient(); c.login()
rets = {}
for a in DL + IV:
    s = LC.fetch_pnl(c, a, timeout=120)
    if s:
        rets[a] = LC.to_returns(s)
    print("  拉到 %-9s %s" % (a, "OK" if s else "失败"))

print("\n跨族相关（dl_riskfree × intraday_pv_feats）:")
for x in DL:
    for y in IV:
        if x in rets and y in rets:
            r = LC.corr(rets[x], rets[y])
            if r is not None:
                print("  %-9s x %-9s  %.4f" % (x, y, r))

# 对已提交池的本地 SC
meta = LC.refresh_submitted(c, max_age=0, path=Path(ROOT) / "30_runs" / "_submitted_meta.json")
store = LC.PnlStore(Path(ROOT) / "30_runs" / "smart_usa_d1_sweet" / "_pnl_cache.json")
print("\n对已提交 USA 池的本地 SC:")
for a in DL + IV:
    if a not in rets:
        continue
    try:
        res = LC.local_sc(rets[a], meta, store, "USA", top=5)
        print("  %-9s %s" % (a, json.dumps(res, ensure_ascii=False)[:300]))
    except Exception as e:  # noqa: BLE001
        print("  %-9s ERR %s: %s" % (a, type(e).__name__, e))
