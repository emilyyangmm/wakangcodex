# -*- coding: utf-8 -*-
"""从回测器 state.json 里取指定家族的最好 alpha 与指标。
用法: py.cmd tools/_dbg_state.py f01659 f01660 f01656
"""
import sys, json

st = json.load(open("30_runs/smart_usa_d1_ra/state.json", encoding="utf-8"))
print("顶层 keys:", list(st.keys())[:20])

# 找存家族的容器
fams = None
for k in ("families", "family", "fams"):
    if isinstance(st.get(k), dict):
        fams = st[k]
        print(f"families 容器 = {k}, {len(fams)} 个")
        break

want = sys.argv[1:]
if fams is None:
    # 递归找
    def walk(o, path=""):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in want:
                    print("FOUND", path + "/" + k, json.dumps(v, ensure_ascii=False)[:800])
                walk(v, path + "/" + k)
        elif isinstance(o, list):
            for i, v in enumerate(o[:200]):
                walk(v, f"{path}[{i}]")
    walk(st)
else:
    for w in want:
        f = fams.get(w)
        if not f:
            print(w, "未找到")
            continue
        print("=" * 70)
        print(w, json.dumps(f, ensure_ascii=False)[:1500])
