"""可提交指标初筛与双2优选分层；实际可提交仍须全部门禁。"""
import math

THRESHOLDS = {"sharpe": 1.58, "fitness": 1.0}
PREFERRED = {"sharpe": 2.0, "fitness": 2.0}

def evaluate(detail):
    missing, below, reasons = [], [], []
    for key, minimum in THRESHOLDS.items():
        raw = (detail or {}).get(key)
        try:
            value = float(raw) if not isinstance(raw, bool) else float("nan")
        except (ValueError, TypeError, OverflowError):
            value = float("nan")
        if not math.isfinite(value):
            missing.append(key)
            reasons.append(f"候选初筛指标 {key} 缺失或非有限数值")
        elif value < minimum:
            below.append(key)
            reasons.append(f"候选初筛指标 {key}={value:g} 低于 {minimum:g}")
    preferred=not missing and not below and all(float((detail or {})[k])>=v for k,v in PREFERRED.items())
    return {"preferred":preferred,"preferred_thresholds":dict(PREFERRED),"tier":"PREFERRED_METRICS" if preferred else "STANDARD_METRICS" if not missing and not below else "RESEARCH",
            "meets": not missing and not below, "missing": missing, "below": below,
            "reasons": reasons, "thresholds": dict(THRESHOLDS)}
