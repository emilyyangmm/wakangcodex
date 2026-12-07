import sys, json
sys.path.insert(0, "lib")
from brain_client import BrainClient
API = "https://api.worldquantbrain.com"
c = BrainClient(); c.login()
for f in ("anl69_best_net_gaap_numest", "anl69_dpsl_new_best_eeps_nxt_yr",
          "anl69_ltgl_dif_best_eeps_cur_yr", "anl69_m21_hs_dvd_yqe"):
    r = c._request("GET", f"{API}/data-fields?instrumentType=EQUITY&region=USA&delay=1&universe=TOP3000&search={f}&limit=5")
    if r.status_code != 200:
        print(f, "->", r.status_code); continue
    for x in (r.json().get("results") or []):
        if x.get("id") == f:
            print(f"{f:42s} type={x.get('type'):8s} cov={x.get('coverage')} users={x.get('userCount')} ds={x.get('dataset',{}).get('id')}")
