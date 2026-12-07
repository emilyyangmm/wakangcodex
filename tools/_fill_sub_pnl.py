# -*- coding: utf-8 -*-
"""只读：把已提交 USA 池的 PnL 补进缓存，供本地 SC 计算。

不耗模拟额度（GET /recordsets/pnl），只占 API 限流。
"""
import json, os, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "lib"), str(ROOT / "tools")):
    sys.path.insert(0, p)
os.chdir(ROOT)
import local_corr as LC  # noqa: E402
from lib.brain_client import BrainClient  # noqa: E402

CACHE = ROOT / "30_runs" / "smart_usa_d1_sweet" / "_pnl_cache.json"
c = BrainClient(); c.login()
meta = LC.refresh_submitted(c, max_age=0, path=ROOT / "30_runs" / "_submitted_meta.json")
store = LC.PnlStore(CACHE)
todo = LC.missing_submitted(meta, store, "USA")
print("已提交 USA 池 %d 条，缺 PnL %d 条" % (len(LC.same_region(meta, "USA")), len(todo)))

ok = 0
for i, aid in enumerate(todo, 1):
    s = LC.fetch_pnl(c, aid, timeout=90)
    if s:
        store.put(aid, s)          # 具体方法名若不同，下面会报错，届时改
        ok += 1
    if i % 10 == 0:
        print("  %d/%d  成功 %d" % (i, len(todo), ok))
    time.sleep(0.3)
store.save()
print("补齐 %d 条，缓存 %s" % (ok, CACHE))
