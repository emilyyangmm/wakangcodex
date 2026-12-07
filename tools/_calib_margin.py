import json, os, statistics as st
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)

sub = json.load(open("30_runs/submitted_pc.json", encoding="utf-8"))
subids = {k for k in sub if isinstance(k, str) and len(k) == 8}
print("已提交清单", len(subids))

rows = [json.loads(l) for l in open("30_runs/platform_alphas.jsonl", encoding="utf-8") if l.strip()]
seen = {}
for r in rows:
    seen[r["id"]] = r
print("本地平台缓存", len(seen))

hit = [(i, seen[i]) for i in subids if i in seen]
print("能对上的", len(hit))
usa = [(i, r) for i, r in hit if r.get("region") == "USA"]
print("其中 USA", len(usa))

for label, grp in (("全部已提交", hit), ("USA 已提交", usa)):
    mg = sorted((r.get("margin") or 0) * 10000 for i, r in grp)
    tv = sorted((r.get("turnover") or 0) for i, r in grp)
    sh = sorted(r.get("sharpe") or 0 for i, r in grp)
    if not mg:
        continue
    q = lambda a, p: a[min(len(a) - 1, int(len(a) * p))]
    print("\n%s n=%d" % (label, len(mg)))
    print("  margin bp: min %.1f p10 %.1f p25 %.1f 中位 %.1f p75 %.1f max %.1f" % (
        mg[0], q(mg, .1), q(mg, .25), st.median(mg), q(mg, .75), mg[-1]))
    print("  换手    : min %.1f%% 中位 %.1f%% max %.1f%%" % (tv[0] * 100, st.median(tv) * 100, tv[-1] * 100))
    print("  Sharpe  : min %.2f 中位 %.2f max %.2f" % (sh[0], st.median(sh), sh[-1]))
    print("  margin<12bp 的条数: %d / %d" % (sum(1 for x in mg if x < 12), len(mg)))
    print("  margin<6bp 的条数 : %d / %d" % (sum(1 for x in mg if x < 6), len(mg)))
