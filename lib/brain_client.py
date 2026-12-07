#!/usr/bin/env python3
"""BRAIN REST API 直连客户端（无需 MCP）。

机制来源：官方顾问培训 machine_lib.py（2026-04 版）+ 本次会话对真实端点的验证。
- 认证:  HTTP Basic Auth → POST /authentication（每次会话 4h token）
- 批量回测: POST /simulations（数组 = multi-simulation）→ Location → Retry-After 轮询
- 凭据:  从 brain_creds.json 读取（本地文件，勿外传）

用法:
    from brain_client import BrainClient
    c = BrainClient()
    c.login()
    c.get_operators()
    results = c.multi_simulate([(expr, settings), ...])
"""
import json, time, os, sys, random
from pathlib import Path
import requests

BRAIN = "https://api.worldquantbrain.com"
CREDS_FILE = Path(__file__).parent / "brain_creds.json"
PROJECT_ENV = Path(__file__).resolve().parents[2] / ".env"


def _load_creds(creds_file) -> dict:
    """优先 brain_creds.json；没有就从项目根 .env 读 WQ_USERNAME / WQ_PASSWORD。"""
    if os.environ.get("WQ_USERNAME") and os.environ.get("WQ_PASSWORD"):
        return {"username": os.environ["WQ_USERNAME"], "password": os.environ["WQ_PASSWORD"]}
    p = Path(creds_file)
    if p.exists():
        return json.load(open(p, encoding="utf-8"))
    if PROJECT_ENV.exists():
        kv = {}
        for line in PROJECT_ENV.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip().strip('"').strip("'")
        if kv.get("WQ_USERNAME") and kv.get("WQ_PASSWORD"):
            return {"username": kv["WQ_USERNAME"], "password": kv["WQ_PASSWORD"]}
    raise FileNotFoundError(
        f"找不到凭据：{p} 不存在，且 {PROJECT_ENV} 里没有 WQ_USERNAME / WQ_PASSWORD"
    )



def _sleep_backoff(n: int):
    time.sleep(min(2 ** n + random.uniform(0, 0.5), 20))


class BrainClient:
    def __init__(self, creds_file: Path | str = CREDS_FILE):
        self.creds = _load_creds(creds_file)
        self.s = requests.Session()
        self.s.auth = (self.creds["username"], self.creds["password"])
        self.user_id = None

    def _request(self, method: str, url: str, **kw) -> requests.Response:
        """带网络级重试（SSL 偶发 EOF / 连接重置 / 超时）的请求。"""
        last = None
        for n in range(5):
            try:
                r = self.s.request(method, url, timeout=30, **kw)
                return r
            except (requests.exceptions.SSLError, requests.exceptions.ConnectionError,
                    requests.exceptions.Timeout) as e:
                last = e
                _sleep_backoff(n)
        raise last

    # ---------- 认证 ----------
    def login(self) -> dict:
        r = self._request("POST", f"{BRAIN}/authentication")
        if r.status_code != 201:
            raise RuntimeError(f"认证失败 {r.status_code}: {r.text[:300]}")
        j = r.json()
        self.user_id = j["user"]["id"]
        return j

    # ---------- 带退避的 GET ----------
    def get(self, url: str, params: dict | None = None, retries: int = 4) -> requests.Response:
        r = self._request("GET", url, params=params)
        n = 0
        while "Retry-After" in r.headers and n < retries:
            t = float(r.headers.get("Retry-After", 1))
            time.sleep(min(t, 25))
            r = self._request("GET", url, params=params)
            n += 1
        if r.status_code == 401:
            self.login()
            r = self._request("GET", url, params=params)
        return r

    # ---------- 工具：算子白名单（幽灵算子守卫） ----------
    def get_operators(self) -> list[str]:
        r = self.get(f"{BRAIN}/operators")
        r.raise_for_status()
        ops = r.json()
        return sorted(o["name"] for o in ops)

    # ---------- 数据集 / 字段 ----------
    def get_datafields(self, dataset_id: str, region="USA", universe="TOP3000", delay=1,
                       instrument_type="EQUITY", limit=50) -> list[dict]:
        params = {"instrumentType": instrument_type, "region": region, "delay": delay,
                  "universe": universe, "limit": limit, "offset": 0}
        params["dataset.id"] = dataset_id  # 字面量参数名，参考 machine_lib
        fields, off = [], 0
        while True:
            p = dict(params); p["offset"] = off
            r = self.get(f"{BRAIN}/data-fields", p)
            if r.status_code != 200:
                print(f"  data-fields 页错误 {r.status_code}: {r.text[:150]}"); break
            j = r.json()
            fields += j.get("results", [])
            total = j.get("count", 0)
            off += limit
            if off >= total:
                break
        return fields

    def get_datasets(self, region="USA", universe="TOP3000", delay=1, limit=50) -> list[dict]:
        params = {"instrumentType": "EQUITY", "region": region, "delay": delay,
                  "universe": universe}
        fields, off = [], 0
        while True:
            p = dict(params); p["limit"] = limit; p["offset"] = off
            r = self.get(f"{BRAIN}/data-sets", p)
            if r.status_code != 200:
                print(f"  data-sets 页错误 {r.status_code}: {r.text[:150]}"); break
            j = r.json()
            fields += j.get("results", [])
            total = j.get("count", 0)
            off += limit
            if off >= total:
                break
        return fields

    def get_pyramid(self, region="USA", universe="TOP3000", delay=1) -> list[dict]:
        """金字塔乘数（数据集的 pyramidMultiplier 属性）。"""
        ds = self.get_datasets(region, universe, delay)
        return [{"id": d.get("id"), "pyramidMultiplier": d.get("pyramidMultiplier"),
                 "alphaCount": d.get("alphaCount"), "category": d.get("category")} for d in ds]

    # ---------- 批量回测（multi-simulation） ----------
    def multi_simulate(self, sim_data_list: list[dict], verbose=True) -> list[dict]:
        """POST /simulations（数组）。返回每条的 {alpha_id, progress, status}。

        API 单次上限 10 条（"A maximum of 10 simulations..."）——超出自动分块串行提交。
        """
        if not sim_data_list:
            return []
        out = []
        for i in range(0, len(sim_data_list), 10):
            chunk = sim_data_list[i:i + 10]
            out.extend(self._simulate_chunk(chunk))
        return out

    def _simulate_chunk(self, sim_data_list: list[dict]) -> list[dict]:
        """单次 ≤10 条的提交+轮询。

        API 规则：≥2 条要包成数组提交；恰好 1 条必须直接提交 dict（包数组会 400）。
        返回 [{alpha_id, simulation, status, error?}]。
        """
        single = len(sim_data_list) == 1
        payload = sim_data_list[0] if single else sim_data_list

        # 429 并发/频率限流 → 退避重试
        # 可用环境变量调长：WQB_SIM_RETRY（尝试次数，默认 6）、WQB_SIM_BACKOFF_MAX（单次最长秒，默认 60）
        # 例：WQB_SIM_RETRY=40 WQB_SIM_BACKOFF_MAX=120 ⇒ 最多等 ~1 小时
        import os
        tries = int(os.environ.get("WQB_SIM_RETRY", "6"))
        cap = int(os.environ.get("WQB_SIM_BACKOFF_MAX", "60"))
        r = None
        for attempt in range(tries):
            r = self._request("POST", f"{BRAIN}/simulations", json=payload)
            if r.status_code == 429:
                wait = min(10 * (attempt + 1), cap)
                print(f"  429 CONCURRENT_SIMULATION_LIMIT, wait {wait}s "
                      f"({attempt + 1}/{tries}) ...", flush=True)
                time.sleep(wait)
                continue
            break
        if r.status_code != 201:
            try:
                err = r.json()
            except Exception:
                err = r.text[:400]
            raise RuntimeError(f"模拟提交失败 {r.status_code}: {err}")
        progress_url = r.headers.get("Location")
        if not progress_url:
            raise RuntimeError(f"无 Location 头: {r.text[:200]}")

        # 🔴 2026-10-09：**POST 一返回 201，这个 URL 就必须落盘** —— 此刻平台上
        #    模拟已经创建、配额已经花掉，而下面任何一步（包括轮询超时）抛异常
        #    都会把它连同整块的 alpha_id 一起带走。
        #    实测代价：b116/b117 各 3 块 × 10 条跑完后进程才抛超时，两条批次的
        #    alpha_id **全部丢失**，只能靠 `/users/self/alphas?order=-dateCreated`
        #    按时间+表达式反查才捞回来（见 `_recover_recent.py`）。
        #    落盘是 O(1) 且一行 jsonl，杜绝这类「白烧配额」。
        try:
            import json as _json
            with open("_sim_trail.jsonl", "a", encoding="utf-8") as _f:
                _f.write(_json.dumps({
                    "t": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "sim": progress_url,
                    "n": len(sim_data_list),
                    "exprs": [(d.get("regular") or "")[:120] for d in sim_data_list],
                }, ensure_ascii=False) + "\n")
        except Exception as _e:                                       # noqa: BLE001
            print("  ⚠ 模拟痕迹落盘失败（不影响回测）：%s" % _e)

        # 轮询进度
        j = None
        t0 = time.time()
        while True:
            if time.time() - t0 > 900:  # 15 分钟上限：防单条模拟卡死无限挂（img_cnn_feature 原始特征曾挂 12min）
                # ⚠️ 2026-09-21 订正: 旧提示写的是"返回已有 children 状态", **与代码相反** ——
                #    这里 break 出去时 `j` 仍是 None, 下面会 `raise`。**超时 = 丢掉这条模拟**,
                #    不是"保住已有 child"。措辞错了会让人以为有部分结果可用。
                print("  ⚠ 模拟轮询超 15min，放弃等待（无结果, 将抛异常丢弃这条）")
                break
            # ⚠️ 2026-10-08 修：这里**必须**吞异常重试。`_request` 自己只退避 5 次
            #    (~1+2+4+8+16s)，代理/网络抖一下就全用完 → 异常冒出去**杀掉整个批次**。
            #    b86 就是这么死的：POST 已成功、头一个 chunk 的 10 条模拟已在跑，
            #    轮询 GET 连挂 5 次 ⇒ 进程崩，alpha_id 全丢（后来靠列表按
            #    `dateCreated` 反查才捞回来）。而上面明明有 900s 预算没用。
            #    **超时才是放弃的理由，单次请求失败不是。**
            try:
                pr = self._request("GET", progress_url)
            except Exception as e:
                print("  ⚠ 轮询请求失败(%s)，%.0fs 内继续重试 ..."
                      % (type(e).__name__, 900 - (time.time() - t0)))
                time.sleep(10)
                continue
            if "Retry-After" in pr.headers:
                time.sleep(min(float(pr.headers["Retry-After"]), 25))
                continue
            if pr.status_code == 204 or not pr.text.strip():
                time.sleep(5)
                continue
            try:
                j = pr.json()
            except Exception:
                time.sleep(5)
                continue
            st = j.get("status")
            if st == "ERROR":
                break  # 立即返回，让调用方查看 children 的报错
            if st != "COMPLETE":
                time.sleep(5)
                continue
            break
        if j is None:
            # 带上真实耗时: 2026-09-21 实测有一条约 **6635s(110 分钟)** 才走到这里,
            # 远大于上面的 900s 闸门 —— 而本函数内没有任何路径能跑那么久,
            # 怀疑是 `requests` 的 timeout=30 属**单次读**超时(不是总时长), 慢速滴流下
            # 单个 GET 能远超 30s, 而 900s 只在两次请求之间检查 ⇒ 闸门管不住单次请求。
            # **此为推测, 未实测**; 带上耗时是为了下次能直接归因。
            raise RuntimeError("批量回测轮询超时 (已等 %.0fs, 闸门 900s): %s"
                               % (time.time() - t0, progress_url))
        if j.get("status") == "ERROR":
            # 🔴 2026-09-15 修: 单条模拟 ERROR 时 `j` 本身就是那个 child, **没有 children**
            # 字段 ⇒ 旧代码返回空列表, 调用方看到 len(res)=0 却看不到任何报错,
            # 白白浪费一轮。这里补上 single 分支。
            if single:
                return [{"alpha_id": j.get("alpha"), "simulation": progress_url,
                         "status": j.get("status"),
                         "error": (j.get("message") or j.get("error") or "")[:200]}]
            results = []
            for child in j.get("children", []):
                cr = self._request("GET", f"{BRAIN}/simulations/{child}")
                cj = cr.json()
                results.append({"alpha_id": cj.get("alpha"), "simulation": child,
                                "status": cj.get("status"),
                                "error": cj.get("message", "")[:200]})
            return results

        # 取每个 child 的 alpha_id
        if single:
            # j 是单条模拟对象本身
            return [{"alpha_id": j.get("alpha"), "simulation": progress_url,
                     "status": j.get("status")}]
        results = []
        for child in j.get("children", []):
            cr = self._request("GET", f"{BRAIN}/simulations/{child}")
            cj = cr.json()
            results.append({"alpha_id": cj.get("alpha"), "simulation": child,
                            "status": cj.get("status")})
        return results

    # ---------- 单条详情 / 门槛 ----------
    def get_alpha_details(self, alpha_id: str) -> dict:
        r = self.get(f"{BRAIN}/alphas/{alpha_id}")
        r.raise_for_status()
        return r.json()

    def get_alpha_yearly_stats(self, alpha_id: str) -> list[dict]:
        """按年统计。返回 [{'year': 2014, 'sharpe': 2.52, ...}, ...]。

        🔴 2026-11-28 修：原来打的是 `/alphas/{id}/yearly-stats` —— **这个路径不存在**，
        平台一律回 404，所以调用方拿到的永远是 []（尾段 TAIL_DEAD 从来没验过）。
        真路径是 `/recordsets/yearly-stats`（`ace_lib.py`、`os_preview.py`、
        `read_candidates.py`、`smart_machine.py` 用的都是这个，只有这里写错了）。

        返回体是 {"schema": {...}, "records": [[...], ...]}，列名在 schema 里，
        必须按 schema 把 records 展开成 dict，不能直接 return r.json()。
        另外这个端点会返回 200 + 空 body 表示「还在算」，此时返回 []。
        """
        r = self.get(f"{BRAIN}/alphas/{alpha_id}/recordsets/yearly-stats")
        if r.status_code == 404:
            return []
        r.raise_for_status()
        if not (r.text or "").strip():
            return []
        body = r.json()
        if not isinstance(body, dict):
            return []
        names = [p.get("name") for p in ((body.get("schema") or {}).get("properties") or [])]
        out = []
        for rec in body.get("records") or []:
            if not names or not isinstance(rec, list):
                continue
            row = dict(zip(names, rec))
            if row.get("year") is not None:
                try:
                    row["year"] = int(row["year"])
                except (TypeError, ValueError):
                    pass
            out.append(row)
        return out

    def get_alpha_pnl(self, alpha_id: str) -> dict:
        r = self.get(f"{BRAIN}/alphas/{alpha_id}/pnl")
        if r.status_code == 404:
            return {}
        r.raise_for_status()
        return r.json()

    def _check_poll(self, alpha_id: str, max_iter: int = 60):
        """GET /alphas/<id>/check，跟随 Retry-After 直到返回完整 JSON。"""
        for _ in range(max_iter):
            r = self._request("GET", f"{BRAIN}/alphas/{alpha_id}/check")
            if "Retry-After" in r.headers:
                time.sleep(min(float(r.headers["Retry-After"]), 30))
                continue
            if r.status_code == 200 and r.text.strip():
                try:
                    return r.json()
                except Exception:
                    time.sleep(5)
                    continue
            if r.status_code == 401:
                self.login()
                continue
            time.sleep(3)
        return None

    def check_correlation(self, alpha_id: str) -> dict:
        """返回 check 结果 dict：{prod_corr, prod_result, self_corr, self_result, failures}。"""
        j = self._check_poll(alpha_id)
        if not j:
            return {}
        checks = j.get("is", {}).get("checks", []) or []
        def find(name):
            c2 = next((c for c in checks if c.get("name") == name), {})
            return c2.get("value"), c2.get("result")
        pc, pcr = find("PROD_CORRELATION")
        sc, scr = find("SELF_CORRELATION")
        failures = [c.get("name") for c in checks if c.get("result") == "FAIL"]
        return {"prod_corr": pc, "prod_result": pcr, "self_corr": sc,
                "self_result": scr, "failures": failures}

    def check_self_correlation(self, alpha_id: str) -> float:
        r = self.get(f"{BRAIN}/alphas/{alpha_id}/self-correlation")
        if r.status_code != 200:
            return None
        return r.json().get("value")

    def compute_mutual_correlation(self, alpha_ids: list[str]) -> list[list]:
        r = self.get(f"{BRAIN}/alphas/mutual-correlation",
                     {"alphaIds": ",".join(alpha_ids)})
        if r.status_code != 200:
            return []
        return r.json()

    # ---------- 设置属性（不提交） ----------
    def set_alpha_properties(self, alpha_id: str, name=None, color=None, tags=None,
                             selection_desc="", combo_desc=""):
        params = {}
        if color is not None:
            params["color"] = color
        if name is not None:
            params["name"] = name
        if tags is not None:
            params["tags"] = tags
        if selection_desc:
            params["regular"] = {"description": selection_desc}
            params["selection"] = {"description": selection_desc}
        if combo_desc:
            params["combo"] = {"description": combo_desc}
        r = self._request("PATCH", f"{BRAIN}/alphas/{alpha_id}", json=params)
        return r.status_code


# ---------- 便捷：标准回测设置 ----------
def make_sim_data(expr: str, region="USA", universe="TOP3000", delay=1, decay=8,
                  neutralization="STATISTICAL", truncation=0.08, max_trade="ON",
                  test_period="P0Y") -> dict:
    return {
        "type": "REGULAR",
        "settings": {
            "instrumentType": "EQUITY",
            "region": region,
            "universe": universe,
            "delay": delay,
            "decay": decay,
            "neutralization": neutralization,
            "truncation": truncation,
            "pasteurization": "ON",
            "testPeriod": test_period,
            "unitHandling": "VERIFY",
            "nanHandling": "ON",
            "language": "FASTEXPR",
            "visualization": False,
            "maxTrade": max_trade,
        },
        "regular": expr,
    }


PPA_CHECK_NAMES = {
    "LOW_TURNOVER", "HIGH_TURNOVER", "LOW_SUB_UNIVERSE_SHARPE",
    "LOW_ROBUST_UNIVERSE_SHARPE", "LOW_ROBUST_UNIVERSE_SHARPE.WITH_RATIO",
    "LOW_ROBUST_UNIVERSE_RETURNS", "LOW_INVESTABILITY_CONSTRAINED_SHARPE",
}


def compute_failed_ppa(details: dict) -> list[dict]:
    """WebDataScope 口径：Failed PPA 计数。LOW_SHARPE 在 value<1 时也算。"""
    checks = details.get("is", {}).get("checks", []) or []
    out = []
    for c in checks:
        name = c.get("name")
        if name in PPA_CHECK_NAMES and c.get("result") not in ("PASS", "PENDING"):
            out.append(c)
        elif name == "LOW_SHARPE" and c.get("value", 1) is not None and c.get("value", 1) < 1:
            out.append(c)
    return out


def compute_failed_ra(details: dict) -> list[dict]:
    """WebDataScope 口径：Failed RA 计数（is.checks 里 RA 清单中 result ∉ {PASS,PENDING} 的项）。"""
    RA_NAMES = {
        "HIGH_TURNOVER", "LOW_TURNOVER", "LOW_FITNESS", "LOW_RETURNS", "LOW_SHARPE",
        "LOW_GLB_AMER_SHARPE", "LOW_GLB_APAC_SHARPE", "LOW_GLB_EMEA_SHARPE", "LOW_ASI_JPN_SHARPE",
        "IS_LADDER_SHARPE", "LOW_2Y_SHARPE", "LOW_SUB_UNIVERSE_SHARPE",
        "LOW_ROBUST_UNIVERSE_SHARPE", "LOW_AFTER_COST_ILLIQUID_UNIVERSE_SHARPE",
        "LOW_INVESTABILITY_CONSTRAINED_SHARPE", "LOW_ROBUST_UNIVERSE_RETURNS",
        "CONCENTRATED_WEIGHT",
    }
    checks = details.get("is", {}).get("checks", []) or []
    return [c for c in checks if c.get("name") in RA_NAMES and c.get("result") not in ("PASS", "PENDING")]


if __name__ == "__main__":
    c = BrainClient()
    print("login:", c.login())
    ops = c.get_operators()
    print("operators:", len(ops))
