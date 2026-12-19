"""Horizon-specific model selection, downside risk and immutable forecast observations."""

import math
import random
from collections import defaultdict
from statistics import mean

from .analysis import HORIZONS, quantile, validation, valuation_stress
from .quality import positive

CASES = ("Bear", "Base", "Bull")
DRIVERS = {
    "Bear": ("需求或獲利轉弱", "估值收縮、流動性降低"),
    "Base": ("營運與市場假設延續", "假設偏離實際成長"),
    "Bull": ("需求或獲利超預期", "利多已反映或估值回落"),
}


def risk(rows, benchmark):
    if len(rows) < 61:
        return {}
    def daily(series):
        return {(a["date"], b["date"]): 100*(b["adjusted"]/a["adjusted"]-1)
                for a, b in zip(series, series[1:])}
    r = daily(rows[-757:])
    tail = quantile(list(r.values()), .05)
    values = dict(n=len(r), var=-tail, cvar=-mean(v for v in r.values() if v <= tail),
                  downside=math.sqrt(252*mean(min(0, v)**2 for v in r.values())), beta=None)
    base = daily(benchmark)
    dates = sorted(r.keys() & base.keys())
    if len(dates) >= 60:
        center = mean(base[k] for k in dates)
        variance = sum((base[k]-center)**2 for k in dates)
        if variance > 0:
            values["beta"] = sum((base[k]-center)*r[k] for k in dates)/variance
    peak = trough = at = 0
    worst = 0
    for i, row in enumerate(rows):
        if row["adjusted"] >= rows[peak]["adjusted"]:
            peak = i
        dd = row["adjusted"]/rows[peak]["adjusted"]-1
        if dd < worst:
            worst, trough, at = dd, i, peak
    recovered = next((i for i in range(trough, len(rows))
                      if rows[i]["adjusted"] >= rows[at]["adjusted"]), None)
    values.update(drawdown=100*worst, peak=rows[at]["date"], trough=rows[trough]["date"],
                  recovery=recovered-trough if recovered is not None else None)
    return values


def bootstrap(prices, paths=1000):
    """Resample consecutive 21-session blocks. Fixed seed for reproducible sensitivity tests."""
    if len(prices) < 505:
        return []
    log = [math.log(r["adjusted"]) for r in prices[-1261:]]
    blocks = [y-x for x, y in zip(log, log[21:])]
    rng = random.Random(73)
    values = [0.0]*paths
    groups = []
    for m in range(1, 37):
        for i in range(paths):
            values[i] += rng.choice(blocks)
        if m not in HORIZONS or len(log) < HORIZONS[m]+1:
            continue
        returns = [100*math.expm1(v) for v in values]
        bounds = [quantile(returns, q) for q in (.10, .35, .65, .90)]
        bands = [dict(case=k, low_return=lo, high_return=hi, weight=None,
                      assumptions=f"{paths} 條路徑，每月重抽 21 交易日的連續還原報酬")
                 for k, lo, hi in zip(CASES, bounds, bounds[1:])]
        groups.append(dict(months=m, method="區塊重抽蒙地卡羅", basis="adjusted", bands=bands,
                           center=quantile(returns, .5)))
    return groups


def constituent_models(data):
    weights = data.get("components", [])
    result = []
    for m in HORIZONS:
        matched = [w for w in weights if str(m) in w["forecasts"]]
        coverage = sum(r["weight"] for r in matched)
        if not 90 <= coverage <= 101:
            continue
        bands = []
        for i, case in enumerate(CASES):
            low, high = [sum(r["weight"] * r["forecasts"][str(m)][i][j] for r in matched)/coverage
                         for j in (0, 1)]
            bands.append(dict(case=case, low_return=low, high_return=high, weight=None,
                              assumptions=f"同日成分股情境按已涵蓋權重 {coverage:.1f}% 正規化，未扣費用及換股成本"))
        result.append(dict(months=m, method="持股加權情境", basis="close", bands=bands))
    return result


def describe(group, band):
    """Separate model inputs, qualitative scenarios and bounds that call for reassessment."""
    case = band["case"]
    empirical = group.get("basis") == "adjusted"
    basket = group["method"] == "持股加權情境"
    if group.get("validation") is not None:
        band.setdefault("assumptions", f"歷史同期間還原報酬分位帶，{group.get('samples', 0)} 個重疊樣本")
    if empirical:
        trigger = {"Bear": "報酬落入歷史分布下段", "Base": "報酬接近歷史分布中段",
                   "Bull": "報酬落入歷史分布上段"}[case]
        invalid = "波動或報酬結構改變，歷史分布失去代表性"
    elif basket:
        trigger = "主要成分股進入相應情境"
        invalid = "持股或權重大幅改變，原加權假設失效"
    else:
        trigger = DRIVERS[case][0]
        invalid = {"Bear": "需求、獲利或估值回升超出假設", "Base": "成長或估值偏離基準假設",
                   "Bull": "成長未達假設或估值回落"}[case]
    band["triggers"] = band.get("triggers") or trigger
    band["risks"] = band.get("risks") or (invalid if empirical or basket else DRIVERS[case][1])
    band["invalidation"] = band.get("invalidation") or invalid
    if not band.get("growth_range"):
        band["driver_note"] = ("未單獨設定成長率或估值倍數" if empirical or basket else
                               "依 AI 引用假設，未提供的成長率或估值倍數不另推算")


def project(model, price, prices, hist, ai, data):
    candidates = []
    if not prices or not positive(price):
        return [], []
    pe = model.get("multiples", {}).get("pe", {})
    if positive(model.get("trailing")) and pe.get("quantiles") and model.get("profile") == "一般企業":
        g = data.get("inputs", {}).get("growth_pct", model.get("growth"))
        if g is not None:
            candidates.extend(valuation_stress(price, price/model["trailing"], eps=model["trailing"],
                                               multiples=pe["quantiles"], growth=g))
    if model.get("profile") == "ETF":
        candidates.extend(constituent_models(data))
    candidates.extend(ai)
    candidates.extend(hist)
    candidates.extend(bootstrap(prices))
    selected = {}
    for group in candidates:
        m = group["months"]
        group.setdefault("basis", "close")
        bands = group["bands"]
        for b in bands:
            b.setdefault("low_price", price*(1+b["low_return"]/100))
            b.setdefault("high_price", price*(1+b["high_return"]/100))
            b.setdefault("weight", None)
            describe(group, b)
        group.setdefault("center", (bands[1]["low_return"]+bands[1]["high_return"])/2)
        # Prefer empirical ranges for short horizons and stock-specific estimates for longer ones.
        if m not in selected or (m <= 3 and "validation" in group):
            selected[m] = group
    return [selected[m] for m in sorted(selected)], candidates


def monitor(existing, models, prices, issued):
    """Freeze the first observation per price date, method and horizon."""
    saved = [dict(r) for r in existing]
    positions = {p["date"]: i for i, p in enumerate(prices)}
    keys = {(r["origin"], r["method"], r["months"]) for r in saved}
    for group in models:
        key = (prices[-1]["date"], group["method"], group["months"])
        if key in keys:
            continue
        saved.append(dict(origin=key[0], method=key[1], months=key[2], issued=issued,
                          center=group["center"], price=prices[-1]["close"], basis=group["basis"],
                          low=group["bands"][0]["low_return"], high=group["bands"][-1]["high_return"]))
        keys.add(key)
    by_model = defaultdict(list)
    for item in saved:
        if "actual" not in item and item["origin"] in positions:
            i = positions[item["origin"]]
            j = i+HORIZONS[item["months"]]
            if j < len(prices) and item["issued"] < prices[j]["date"] <= issued:
                basis = item["basis"]
                if basis == "close" and abs(prices[i]["close"]/item["price"]-1) > .005:
                    item["excluded"] = "基期價格遭修訂或分割"
                    continue
                if not item.get("excluded"):
                    actual = 100*(prices[j][basis]/prices[i][basis]-1)
                    item.update(actual=actual, maturity=prices[j]["date"])
        if "actual" in item:
            by_model[item["method"], item["months"]].append(
                (item["center"], item["actual"], item["low"], item["high"]))
    stats = [dict(method=k[0], months=k[1], **validation(v)) for k, v in sorted(by_model.items())]
    closed = sorted((r for r in saved if "actual" in r), key=lambda r: r["maturity"], reverse=True)
    return saved, dict(stats=stats, recent=closed[:25], pending=sum(
        "actual" not in r and not r.get("excluded") for r in saved),
        excluded=sum(bool(r.get("excluded")) for r in saved))
