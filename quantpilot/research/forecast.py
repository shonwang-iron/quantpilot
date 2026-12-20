"""Horizon-specific model selection, downside risk and immutable forecast observations."""

import math
from statistics import mean

from . import evaluation, simulation, sessions
from .analysis import HORIZONS, valuation_stress
from .quality import positive

CASES = ("Bear", "Base", "Bull")
DRIVERS = {
    "Bear": ("需求或獲利轉弱", "估值收縮、流動性降低"),
    "Base": ("營運與市場假設延續", "假設偏離實際成長"),
    "Bull": ("需求或獲利超預期", "利多已反映或估值回落"),
}


def risk(rows, benchmark, market="TW"):
    if len(rows) < 61:
        return {}
    def daily(series):
        return {(a["date"], b["date"]): 100*(b["adjusted"]/a["adjusted"]-1)
                for a, b in zip(series, series[1:]) if sessions.continuous(a, b, market)}
    r = daily(rows[-757:])
    if len(r) < 60:
        return {}
    tail = simulation.distribution(sorted(r.values()))
    values = dict(n=len(r), var=tail["var"], cvar=tail["cvar"],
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


def bootstrap(prices, paths=simulation.PATHS, market="TW"):
    return simulation.run(prices, paths, market)


def constituent_models(data):
    weights = data.get("components", [])
    result = []
    for m in HORIZONS:
        matched = [w for w in weights if str(m) in w["forecasts"]]
        coverage = sum(r["weight"] for r in matched)
        if not 90 <= coverage <= 100.000001:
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


def project(model, price, prices, hist, ai, data, market="TW"):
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
    candidates.extend(bootstrap(prices, market=market))
    selected = {}
    for group in candidates:
        m = group["months"]
        group.setdefault("basis", "close")
        group.setdefault("version", evaluation.version(group))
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
    return [{k: v for k, v in selected[m].items() if k not in ("simulation", "walk")}
            for m in sorted(selected)], candidates


def monitor(existing, models, prices, issued, market="TW"):
    return evaluation.monitor(existing, models, prices, issued, market)
