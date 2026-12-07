# -*- coding: utf-8 -*-
"""打印某家族的全部 key 与容器大小，用于定位「一阶」结果存在哪。"""
import sys, json

st = json.load(open("30_runs/smart_usa_d1_ra/state.json", encoding="utf-8"))
f = st["families"][sys.argv[1] if len(sys.argv) > 1 else "f01659"]
for k, v in f.items():
    if isinstance(v, list):
        print(f"{k:18s} list[{len(v)}]")
        if v and isinstance(v[0], dict):
            print("     首元素 keys:", list(v[0].keys()))
            print("     首元素:", json.dumps(v[0], ensure_ascii=False)[:400])
    elif isinstance(v, dict):
        print(f"{k:18s} dict[{len(v)}] keys={list(v.keys())[:8]}")
    else:
        s = str(v)
        print(f"{k:18s} {type(v).__name__}: {s[:120]}")
