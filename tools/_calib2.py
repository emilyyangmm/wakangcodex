import json, os, statistics as st, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
from lib.brain_client import BrainClient

sub = json.load(open("30_runs/submitted_pc.json", encoding="utf-8"))
ids = [k for k, v in sub.items() if isinstance(v, dict) and len(k) == 8]
out_path = "30_runs/_submitted_margin.json"
out = {}
if os.path.exists(out_path):
    out = json.load(open(out_path, encoding="utf-8"))
c = BrainClient(); c.login()
for i, aid in enumerate(ids, 1):
    if aid in out and out[aid].get("ok"):
        continue
    try:
        d = c.get_alpha_details(aid)
        is_ = d.get("is") or {}
        s = d.get("settings") or {}
        out[aid] = {"ok": True, "region": s.get("region"), "status": d.get("status"),
                    "sh": is_.get("sharpe"), "fit": is_.get("fitness"), "tvr": is_.get("turnover"),
                    "mg": (is_.get("margin") or 0) * 10000, "dd": (is_.get("drawdown") or 0) * 100}
    except Exception as exc:  # noqa: BLE001
        out[aid] = {"ok": False, "err": str(exc)[:80]}
    if i % 20 == 0:
        json.dump(out, open(out_path, "w", encoding="utf-8"), ensure_ascii=False)
        print("...", i, flush=True)
json.dump(out, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

ok = [v for v in out.values() if v.get("ok")]
for label in ("USA", "ALL"):
    grp = [v for v in ok if label == "ALL" or v["region"] == "USA"]
    if not grp:
        continue
    mg = sorted(v["mg"] or 0 for v in grp)
    tv = sorted(v["tvr"] or 0 for v in grp)
    sh = sorted(v["sh"] or 0 for v in grp)
    q = lambda a, p: a[min(len(a) - 1, int(len(a) * p))]
    print("\n%s n=%d" % (label, len(grp)))
    print("  margin bp: min %.1f p10 %.1f p25 %.1f 中位 %.1f p75 %.1f max %.1f" % (
        mg[0], q(mg, .1), q(mg, .25), st.median(mg), q(mg, .75), mg[-1]))
    print("  换手: 中位 %.1f%% p75 %.1f%%" % (st.median(tv) * 100, q(tv, .75) * 100))
    print("  Sharpe: 中位 %.2f" % st.median(sh))
    print("  margin<6bp: %d/%d   <12bp: %d/%d   >=20bp: %d/%d" % (
        sum(1 for x in mg if x < 6), len(mg), sum(1 for x in mg if x < 12), len(mg),
        sum(1 for x in mg if x >= 20), len(mg)))
