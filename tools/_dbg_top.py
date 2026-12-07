# -*- coding: utf-8 -*-
"""打印回测器 state.json 顶层各容器的规模与首元素结构。"""
import json
st = json.load(open("30_runs/smart_usa_d1_ra/state.json", encoding="utf-8"))
for k, v in st.items():
    if isinstance(v, list):
        print(f"{k:16s} list[{len(v)}]")
        if v and isinstance(v[0], dict):
            print("     keys:", list(v[0].keys()))
            print("     首:", json.dumps(v[0], ensure_ascii=False)[:350])
    elif isinstance(v, dict):
        print(f"{k:16s} dict[{len(v)}] keys={list(v.keys())[:6]}")
        k0 = next(iter(v), None)
        if k0 is not None and isinstance(v[k0], dict):
            print(f"     [{k0}] keys:", list(v[k0].keys())[:14])
            print("     首:", json.dumps(v[k0], ensure_ascii=False)[:350])
    else:
        print(f"{k:16s} {type(v).__name__}: {str(v)[:100]}")
