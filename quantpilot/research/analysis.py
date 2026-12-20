"""Transparent calculations; absent inputs remain absent."""

import math
import re
import calendar
from datetime import date
from statistics import mean, pstdev

from .ai import SCORE_KEYS
from .intelligence import prepare_events, sentiment, sentiment_score

WEIGHTS = dict(zip(SCORE_KEYS, (20, 20, 15, 15, 15, 5, 5, 5)))
LABELS = dict(zip(SCORE_KEYS, ("公司基本面", "產業成長性", "財務健康程度", "競爭優勢",
                              "股價估值合理性", "市場情緒", "技術面", "總體經濟環境")))


def quantile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * p
    lo = int(index)
    return ordered[lo] + (ordered[min(lo + 1, len(ordered) - 1)] - ordered[lo]) * (index - lo)


def ema(values, span):
    if not values:
        return []
    alpha = 2 / (span + 1)
    result = [values[0]]
    for value in values[1:]:
        result.append(alpha * value + (1 - alpha) * result[-1])
    return result


def technical(prices, benchmark=None):
    if not prices:
        return {}
    prices = sorted(prices, key=lambda r: r["date"])
    closes = [r["adjusted"] for r in prices]
    if any(x <= 0 or not math.isfinite(x) for x in closes):
        raise ValueError("價格須為有限正數")
    averages = {str(n): mean(closes[-n:]) if len(closes) >= n else None
                for n in (5, 10, 20, 60, 120, 240)}
    rsi = None
    if len(closes) >= 15:
        changes = [b - a for a, b in zip(closes, closes[1:])]
        gain = mean(max(x, 0) for x in changes[:14])
        loss = mean(max(-x, 0) for x in changes[:14])
        for x in changes[14:]:
            gain, loss = (13 * gain + max(x, 0)) / 14, (13 * loss + max(-x, 0)) / 14
        rsi = (100 if gain else 50) if loss == 0 else 100 - 100 / (1 + gain / loss)
    macd = signal = histogram = None
    if len(closes) >= 35:
        line = [a - b for a, b in zip(ema(closes, 12), ema(closes, 26))]
        macd, signal = line[-1], ema(line, 9)[-1]
        histogram = macd - signal
    bands = None
    if len(closes) >= 20:
        center, sd = mean(closes[-20:]), pstdev(closes[-20:])
        bands = {"lower": center - 2 * sd, "middle": center, "upper": center + 2 * sd}
    peak, drawdown = closes[0], 0
    for x in closes:
        peak = max(peak, x)
        drawdown = min(drawdown, x / peak - 1)
    daily = [math.log(b / a) for a, b in zip(closes, closes[1:])]
    vol = pstdev(daily[-252:]) * math.sqrt(252) if len(daily) >= 20 else None
    volumes = [r["volume"] for r in prices[-20:] if r.get("volume") is not None]
    if averages["60"] is not None and averages["20"] is not None:
        state = ("多頭趨勢" if closes[-1] > averages["20"] > averages["60"] else
                 "空頭趨勢" if closes[-1] < averages["20"] < averages["60"] else "盤整或方向未明")
    else:
        state = "資料不足"
    if rsi is not None and rsi >= 70:
        state += "，RSI 偏熱"
    elif rsi is not None and rsi <= 30:
        state += "，RSI 超賣"
    if histogram is not None and len(closes) >= 61:
        recent = closes[-60:-1]
        if closes[-1] > max(recent):
            state += "，可能突破區間"
        elif closes[-1] < min(recent):
            state += "，可能跌破區間"
    relative = {}
    if benchmark:
        base = {r["date"]: r["adjusted"] for r in benchmark}
        paired = [(r["date"], r["adjusted"], base[r["date"]]) for r in prices if r["date"] in base]
        for n in (20, 60, 252):
            if len(paired) > n and paired[-n-1][2] > 0 and paired[-1][2] > 0:
                relative[str(n)] = ((paired[-1][1] / paired[-n-1][1]) /
                                    (paired[-1][2] / paired[-n-1][2]) - 1) * 100
    return {"date": prices[-1]["date"], "averages": averages, "rsi14": rsi,
            "macd": macd, "macd_signal": signal, "macd_histogram": histogram,
            "bollinger20": bands, "support": quantile(closes[-60:], .1) if len(closes) >= 60 else None,
            "resistance": quantile(closes[-60:], .9) if len(closes) >= 60 else None,
            "max_drawdown_pct": drawdown * 100, "annualized_volatility_pct": vol * 100 if vol else vol,
            "volume": prices[-1].get("volume"), "volume_mean20": mean(volumes) if len(volumes) == 20 else None,
            "relative_return_pct": relative, "state": state,
            "series": [{"date": r["date"], "close": r["adjusted"],
                        "ma20": mean(closes[i-19:i+1]) if i >= 19 else None}
                       for i, r in enumerate(prices)]}




def latest_facts(facts):
    result = {}
    for row in facts:
        if row.get("value") is None:
            continue
        key = row["metric"]
        # Discrete quarterly and annual facts may share an end date. Prefer annual for flow summaries.
        annual = False
        if row.get("start"):
            annual = (date.fromisoformat(row["period"]) - date.fromisoformat(row["start"])).days > 300
        period = row.get("period") or ""
        if re.fullmatch(r"\d{4}-Q[1-4]", period):
            year, quarter = int(period[:4]), int(period[-1])
            month = quarter * 3
            end = date(year, month, calendar.monthrange(year, month)[1]).isoformat()
        elif re.fullmatch(r"\d{4}-\d{2}", period):
            year, month = map(int, period.split("-"))
            end = date(year, month, calendar.monthrange(year, month)[1]).isoformat()
        else:
            end = period
        priority = (end, annual, bool(row.get("evidence", {}).get("official")))
        old = result.get(key)
        if old is None or priority > old[0]:
            result[key] = (priority, row)
    return {key: value[1] for key, value in result.items()}


def financials(facts, price=None):
    current = latest_facts(facts)
    derived = {}
    for numerator, denominator, label in (
        ("gross_profit", "revenue", "gross_margin"),
        ("operating_income", "revenue", "operating_margin"),
        ("liabilities", "assets", "liabilities_ratio")):
        a, b = current.get(numerator), current.get(denominator)
        if (a and b and a["period"] == b["period"] and a.get("start") == b.get("start")
                and a["unit"] == b["unit"] and b["value"]):
            derived[label] = {"value": 100 * a["value"] / b["value"], "unit": "%", "period": a["period"],
                              "evidence": a["evidence"], "method": numerator + " / " + denominator,
                              "numerator": a["value"], "denominator": b["value"]}
    a, b = current.get("operating_cash_flow"), current.get("capex")
    if a and b and a["period"] == b["period"] and a.get("start") == b.get("start") and a["unit"] == b["unit"]:
        derived["free_cash_flow"] = {"value": a["value"] - abs(b["value"]), "unit": a["unit"],
                                     "period": a["period"], "evidence": a["evidence"],
                                     "method": "營業現金流減購置不動產廠房設備",
                                     "operands": [a["value"], abs(b["value"])]}
    income, equity = current.get("net_income_ytd"), current.get("parent_equity")
    if (income and equity and income["period"] == equity["period"] and equity["value"] > 0
            and income["unit"] == equity["unit"] and re.fullmatch(r"\d{4}-Q[1-4]", income["period"])):
        quarter = int(income["period"][-1])
        derived["roe_annualized"] = {"value": income["value"] * 4 / quarter / equity["value"] * 100,
            "unit": "%", "period": income["period"], "evidence": income["evidence"],
            "method": "累計歸母淨利年化／期末歸母權益，非平均權益 ROE",
            "numerator": income["value"]*4/quarter, "denominator": equity["value"]}
    if price and price > 0:
        quarters = [r for r in facts if r["metric"] == "eps" and r.get("start") and
                    75 <= (date.fromisoformat(r["period"]) - date.fromisoformat(r["start"])).days <= 105]
        quarters = sorted({r["period"]: r for r in quarters}.values(), key=lambda r: r["period"])[-4:]
        if (len(quarters) == 4 and all(r["unit"] == "USD/shares" for r in quarters) and
                all(70 <= (date.fromisoformat(b["period"]) -
                date.fromisoformat(a["period"])).days <= 110 for a, b in zip(quarters, quarters[1:]))
                and quarters[-1]["period"] == current.get("eps", {}).get("period")):
            ttm = sum(r["value"] for r in quarters)
            derived["eps_ttm"] = {"value": ttm, "unit": "USD/shares", "period": quarters[-1]["period"],
                                   "evidence": quarters[-1]["evidence"], "method": "最近四季稀釋 EPS 合計",
                                   "operands": [r["value"] for r in quarters]}
            if ttm > 0:
                derived["pe"] = {"value": price/ttm, "unit": "倍", "period": quarters[-1]["period"],
                                 "evidence": quarters[-1]["evidence"], "method": "最新價格／近四季 EPS",
                                 "numerator": price, "denominator": ttm}
        equity, shares = current.get("equity"), current.get("shares")
        if (equity and shares and equity["period"] == shares["period"] and shares["value"] > 0
                and equity["value"] > 0):
            derived["pb"] = {"value": price / (equity["value"]/shares["value"]), "unit": "倍",
                             "period": equity["period"], "evidence": equity["evidence"],
                             "method": "最新價格／每股期末權益",
                             "numerator": price, "denominator": equity["value"]/shares["value"]}
    comparisons = {}
    for metric in ("revenue", "net_income", "eps", "revenue_ytd", "net_income_ytd", "eps_ytd"):
        a = current.get(metric)
        if not a:
            continue
        candidates = []
        for b in facts:
            if b["metric"] != metric or b["unit"] != a["unit"] or b["value"] is None:
                continue
            # Compare only equivalent periods, including fiscal-quarter duration.
            p, q = a["period"], b["period"]
            if re.fullmatch(r"\d{4}-Q[1-4]", p or "") and re.fullmatch(r"\d{4}-Q[1-4]", q or ""):
                match = int(p[:4]) - int(q[:4]) == 1 and p[-2:] == q[-2:]
            elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", p or "") and re.fullmatch(r"\d{4}-\d{2}-\d{2}", q or ""):
                match = abs((date.fromisoformat(p) - date.fromisoformat(q)).days - 365) <= 15
                if bool(a.get("start")) != bool(b.get("start")):
                    match = False
                elif a.get("start"):
                    da = (date.fromisoformat(p) - date.fromisoformat(a["start"])).days
                    db = (date.fromisoformat(q) - date.fromisoformat(b["start"])).days
                    match = match and abs(da - db) < 15
            else:
                match = False
            if match:
                candidates.append(b)
        if candidates and candidates[0]["value"] != 0:
            b = candidates[0]
            comparisons[metric + "_yoy"] = {"value": 100 * (a["value"] / abs(b["value"]) -
                b["value"] / abs(b["value"])), "period": a["period"], "unit": "%",
                "method": "(本期－去年同期) / 去年同期絕對值",
                "numerator": a["value"]-b["value"], "denominator": abs(b["value"])}
    return {"latest": current, "derived": derived, "comparisons": comparisons}


HORIZONS = {1: 21, 3: 63, 6: 126, 12: 252, 36: 756}


def validation(points):
    # Percentage points. Flat return is the out-of-sample baseline.
    errors = [pred-actual for pred, actual, lo, hi in points]
    def direction(x):
        return (x > 0) - (x < 0)
    return dict(origins=len(points), mae_pct=mean(map(abs, errors)) if points else None,
                rmse_pct=math.sqrt(mean(x*x for x in errors)) if points else None,
                coverage=mean(lo <= actual <= hi for _, actual, lo, hi in points) if points else None,
                width_pct=mean(hi-lo for _, _, lo, hi in points) if points else None,
                direction=mean(direction(p) == direction(a) for p, a, _, _ in points) if points else None,
                flat_mae_pct=mean(abs(a) for _, a, _, _ in points) if points else None)


def historical_scenarios(prices, market="TW"):
    """Empirical return bands, with a purged expanding-window evaluation."""
    from . import evaluation
    segments = evaluation.segment_ids(prices, market)
    closes = [r["adjusted"] for r in prices]
    output = []
    for months, horizon in HORIZONS.items():
        if len(closes) < 2 * horizon + 60:
            continue
        returns = [closes[i+horizon]/closes[i]-1 if segments[i] == segments[i+horizon] else None
                   for i in range(len(closes)-horizon)]
        valid = [v for v in returns if v is not None]
        if len(valid) < evaluation.MIN_TRAIN:
            continue
        bands = [(name, quantile(valid, lo) * 100, quantile(valid, hi) * 100)
                 for name, lo, hi in (("Bear", .1, .35), ("Base", .35, .65), ("Bull", .65, .9))]
        center = quantile(valid, .5)*100
        walk = evaluation.replay(prices, months, returns, center)
        output.append({"months": months, "method": "歷史調整價報酬分位帶", "version": evaluation.VERSION,
                       "bands": [{"case": name, "low_return": lo, "high_return": hi}
                                 for name, lo, hi in bands],
                       "samples": len(valid), "overlapping": True,
                       "basis": "adjusted", "center": center, "validation": walk["stats"], "walk": walk})
    return output


def valuation_stress(price, pe, *, eps=None, multiples=None, growth=0):
    """Absolute exit multiples rather than a percentage of current PE."""
    if not price or not pe or price <= 0 or pe <= 0:
        return []
    # Default grid is for standalone sensitivity tests only. Reports pass observed percentiles.
    anchors = multiples if multiples is not None else [8, 12, 16, 20, 24]
    base = price/pe if eps is None else eps
    if base <= 0 or len(anchors) != 5 or min(anchors) <= 0 or anchors != sorted(anchors):
        return []
    central = max(-15, min(20, growth))
    result = []
    for months in (1, 3, 6, 12, 36):
        cases = []
        for name, a, b, start, end in (("Bear", -15, -5, 0, 1), ("Base", -5, 5, 1, 3),
                                       ("Bull", 5, 15, 3, 4)):
            # Gradual repricing towards historical multiples over the first year.
            blend = min(1, months/12)
            low, high = [pe*(1-blend) + anchors[k]*blend for k in (start, end)]
            lo = base*(1+(central+a)/100)**(months/12)*low
            hi = base*(1+(central+b)/100)**(months/12)*high
            cases.append(dict(case=name, low_price=lo, high_price=hi, low_return=(lo/price-1)*100,
                              high_return=(hi/price-1)*100, weight=None, growth_range=[central+a, central+b],
                              pe_range=[low, high],
                              assumptions=f"EPS {base:.2f}，年增 {central+a:.1f}～{central+b:.1f}%，期末 PE {low:.2f}～{high:.2f} 倍"))
        result.append(dict(months=months, method="EPS × 歷史 PE 敏感度" if multiples else "假設性 EPS × PE 壓力測試",
                           bands=cases, basis="close"))
    return result


def scores(fin, tech, mood, ai=None, is_fund=False, model=None):
    if is_fund:
        from .etf import rating
        return rating(model or {}, mood)
    values = dict((model or {}).get("scores", {}))
    def set_score(key, value, reason):
        values[key] = {"score": max(0, min(100, value)), "rationale": reason}
    if tech.get("averages", {}).get("20") and tech["averages"].get("60"):
        ma = tech["averages"]
        set_score("technical", 75 if ma["20"] > ma["60"] else 25,
                  "20 日均線高於 60 日為 75 分，否則 25 分")
    m = mood["windows"]["30"]
    if m["count"] >= 5:
        set_score("sentiment", 50 + m["index"] / 2, "30 日去重樣本情緒指數，50 + 指數 / 2")
    for row in (ai or {}).get("scores", []):
        key, value = row["category"], row["score"]
        if key == "sentiment" and m["count"] < 5:
            continue
        if key in SCORE_KEYS and key not in values and value is not None and 0 <= value <= 100:
            values[key] = {"score": value, "rationale": "AI 研究推論：" + row["rationale"],
                           "urls": row["urls"]}
    return combine(values, WEIGHTS, LABELS)


def combine(values, weights, labels):
    for key in weights:
        values.setdefault(key, {"score": None, "rationale": "資料不足，未評估"})
    coverage = sum(weights[k] for k, v in values.items() if v["score"] is not None)
    subtotal = sum(weights[k] * v["score"] / 100 for k, v in values.items() if v["score"] is not None)
    total = subtotal if coverage == 100 else None
    label = ("資料不足，無完整總分" if total is None else "研究條件高度正向" if total >= 85 else
             "研究條件偏正向" if total >= 70 else "中性觀察" if total >= 55 else
             "風險偏高" if total >= 40 else "高度風險")
    return {"items": {key: values[key] for key in weights}, "coverage": coverage, "weighted_points": subtotal,
            "total": total, "label": label, "labels": labels, "weights": weights}
