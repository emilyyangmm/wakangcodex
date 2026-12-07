# -*- coding: utf-8 -*-
"""只读：算 6 条 quantile_label 候选之间的两两相关，判断能不能交第二条。

判据来自总纲 P24：同族 SC 会立刻抬高（Average Self Corr 0.36/0.61）。
本地用 PnL 日收益算，和平台 SC 口径不完全一样，但能判断「是不是同一根信号」。
"""
import itertools, json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "lib"), os.path.join(ROOT, "tools")):
    sys.path.insert(0, p)
os.chdir(ROOT)
import local_corr as LC  # noqa: E402
from lib.brain_client import BrainClient  # noqa: E402

PICK = ["QPW1NVVM", "3qGMP7NP", "9qGzXq9o", "pwWqxglx", "MPgjxXvM",
        "YPljxo3w", "ZYXRMaZ8", "pwWqR0AX"]

c = BrainClient(); c.login()
rets = {}
for a in PICK:
    try:
        series = LC.fetch_pnl(c, a, timeout=120)   # 内部已处理 Retry-After 轮询
        if series:
            rets[a] = LC.to_returns(series)
            print("  %-9s PnL %d 天" % (a, len(series)))
        else:
            print("  %-9s 无 PnL" % a)
    except Exception as e:  # noqa: BLE001
        print("  %-9s ERR %s: %s" % (a, type(e).__name__, e))

print("\n两两相关（本地日收益）:")
ids = [a for a in PICK if a in rets]
for x, y in itertools.combinations(ids, 2):
    r = LC.corr(rets[x], rets[y])
    if r is None: continue
    flag = "  ← 同族高危" if r > 0.7 else ("  ← 偏高" if r > 0.5 else "")
    print("  %-9s x %-9s  %.4f%s" % (x, y, r, flag))
