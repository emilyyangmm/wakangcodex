import json, math
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
rows = [r for r in json.loads((ROOT/"40_analysis/recency_scan_usa_d1_ra.json").read_text(encoding="utf-8"))
        if r["recent2y"] is not None and r["sharpe"] is not None]
n = len(rows)
def rank(v):
    s = sorted(range(n), key=lambda i: v[i])
    rk = [0]*n
    for pos, i in enumerate(s): rk[i] = pos
    return rk
a = [abs(r["sharpe"]) for r in rows]; b = [r["recent2y"] for r in rows]
def pear(x, y):
    mx, my = sum(x)/n, sum(y)/n
    num = sum((i-mx)*(j-my) for i, j in zip(x, y))
    den = math.sqrt(sum((i-mx)**2 for i in x)*sum((j-my)**2 for j in y))
    return num/den if den else 0
print(f"n={n}  Pearson(|全期Sh|, 近两年均值) = {pear(a,b):+.3f}")
print(f"        Spearman 秩相关              = {pear(rank(a),rank(b)):+.3f}")
print(f"  全期 |Sh| ≥1.2 的族: {[r['tag'] for r in rows if abs(r['sharpe'])>=1.2]}")
print(f"  近两年 ≥1.0 的族  : {[r['tag'] for r in rows if r['recent2y']>=1.0]}")
print(f"  符号翻转（全期与近两年反号）: {sum(1 for r in rows if r['sharpe']*r['recent2y']<0)}/{n}")
print(f"  全期 |Sh|<0.8 但近两年 ≥0.7 : {[r['tag'] for r in rows if abs(r['sharpe'])<0.8 and r['recent2y']>=0.7]}")
