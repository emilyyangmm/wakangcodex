# -*- coding: utf-8 -*-
"""扫 ledger.jsonl，按 best.sharpe 排序输出某天的家族，供挑有信号的拿去调。
用法: py.cmd tools/pick_ledger.py [日期=2026-11-25] [最少条数=20]
"""
import sys, json, collections

date = sys.argv[1] if len(sys.argv) > 1 else "2026-11-25"
topn = int(sys.argv[2]) if len(sys.argv) > 2 else 30

rows = []
for line in open("30_runs/ledger.jsonl", encoding="utf-8"):
    line = line.strip()
    if not line:
        continue
    try:
        d = json.loads(line)
    except Exception:
        continue
    if d.get("date") != date:
        continue
    b = d.get("best") or {}
    aid = b.get("aid") or b.get("alpha_id") or ""
    rows.append({
        "tag": d.get("tag"),
        "ds": d.get("dataset"),
        "field": d.get("field"),
        "sh": b.get("sharpe") or 0,
        "fit": b.get("fitness") or 0,
        "tvr": b.get("tvr") or 0,
        "margin": b.get("margin"),
        "aid": aid,
        "verdict": d.get("verdict"),
        "rc": ",".join(d.get("reason_codes") or []),
        "n": d.get("alphas"),
    })

print(f"{date} 家族总数: {len(rows)}")
print("\n=== 按 Sharpe 排序前 %d ===" % topn)
print(f"{'sh':>5} {'fit':>5} {'tvr':>7} {'margin':>7} {'n':>3}  {'dataset':<24} {'field':<46} {'verdict':<16} alpha")
for r in sorted(rows, key=lambda x: -x["sh"])[:topn]:
    print(f"{r['sh']:5.2f} {r['fit']:5.2f} {r['tvr']:7.3f} "
          f"{(r['margin'] if r['margin'] is not None else 0):7.1f} {r['n'] or 0:3d}  "
          f"{(r['ds'] or '')[:24]:<24} {(r['field'] or '')[:46]:<46} {r['verdict']:<16} {r['aid']}")

print("\n=== verdict 分布 ===")
for k, v in collections.Counter(r["verdict"] for r in rows).most_common():
    print("  ", k, v)
