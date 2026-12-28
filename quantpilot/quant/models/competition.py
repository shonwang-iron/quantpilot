"""A read-only evidence screen. Neither the forecast registry nor model weights are changed."""
from math import isfinite
from statistics import fmean

from . import MODELS, optional
from .walk import BLOCK, REPEATS
from ...research import evaluation

COVERAGE = .80


def finite(value):
    return type(value) in (int, float) and isfinite(value)


def compare(view):
    common = view["comparison"]
    dates = common["testOrigins"]
    meta = {r["model"]:r for r in common["rows"]}
    grid = {m["model"]:{p["origin"]:p for p in m["points"]} for m in view["models"]}
    results = []
    runtime = view.get("runtime") or {}
    required = max(common["minimum"], evaluation.MIN_TEST, BLOCK*REPEATS)
    baseline = [name for name in MODELS if name in grid]
    valid = len(dates) >= required and len(baseline) == len(MODELS) and dates == sorted(set(dates))
    # Only examine shared, matured test observations after each model's calibration.
    def paired(name):
        series = grid[name]
        if set(dates).intersection(list(series)[:evaluation.CALIBRATION]):
            return False
        last = ""
        for d in dates:
            row, ref = series.get(d), grid["median"].get(d)
            if (not row or not ref or last > d or row["maturity"] <= d
                    or row["maturity"] != ref["maturity"] or row["actual"] != ref["actual"]
                    or not finite(row["error"])):
                return False
            last = row["maturity"]
        return True

    def mae(name, window):
        return fmean(abs(grid[name][d]["error"]) for d in window)

    valid = valid and all(paired(k) for k in baseline)
    valid = valid and all(k in meta for k in baseline)
    best = min(baseline, key=lambda k: mae(k, dates)) if valid else None
    for m in view["models"]:
        key = m["model"]
        if key in MODELS:
            continue
        time = runtime.get("models", {}).get(key)
        capacity = common["total"]
        if key in optional.SPECS:
            capacity = min(capacity, optional.MAX_REPLAY)
        available = meta.get(key, {}).get("available", 0)
        coverage = available / capacity if capacity else None
        reasons, windows = [], []
        score = None
        if key not in meta:
            reasons.append("未列入同版共同測試")
        # An expired registration window does not invalidate historical observations.
        if view.get("evidenceBlock"):
            reasons.append(view["evidenceBlock"])
        if m.get("failure"):
            reasons.append(m["failure"])
        if not valid or not paired(key):
            reasons.append("共同測試不足或日期、結果未配對")
        else:
            score = mae(key, dates)
            for i in range(REPEATS, 0, -1):
                end = len(dates)-(i-1)*BLOCK
                period = dates[end-BLOCK:end]
                windows.append(dict(start=period[0], end=grid[key][period[-1]]["maturity"],
                                    mae=mae(key,period), base=mae(best,period)))
            if score >= mae(best, dates) or not all(w["mae"] < w["base"] for w in windows):
                reasons.append("整段或最近三窗未穩定優於簡單基準")
        if coverage is None or coverage < COVERAGE or coverage > 1:
            reasons.append("可用率不足")
        if not finite(time) or not 0 <= time <= optional.TIMEOUT:
            reasons.append("成本未知或超出時間預算")
        results.append(dict(method=m["method"], model=key, version=m["version"], seconds=time,
                            available=available, capacity=capacity, coverage=coverage, windows=windows,
                            mae=score, reasons=reasons, eligible=not reasons))
    for attempt in view.get("optional", []):
        if attempt.get("reason") and attempt["reason"] != "未選用":
            results.append(dict(method=attempt["method"], model=attempt["model"], version=attempt.get("package"),
                                seconds=runtime.get("elapsed"), available=0, capacity=min(optional.MAX_REPLAY,common["total"]),
                                coverage=None, windows=[], mae=None, reasons=[attempt["reason"]], eligible=False))
    qualified = sorted((r for r in results if r["eligible"]),
                       key=lambda r:(r["mae"], -r["coverage"], r["seconds"]))
    return dict(rows=results, n=len(dates), minimum=required, seconds=optional.TIMEOUT,
                threshold=COVERAGE, base=meta[best]["method"] if best else None,
                baseMAE=mae(best,dates) if best else None, candidate=qualified[0]["method"] if qualified else None)
