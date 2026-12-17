"""Transparent calculations; absent inputs remain absent."""

import math
import re
import calendar
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import mean, pstdev
from urllib.parse import urlsplit

from .ai import SCORE_KEYS
from .sampling import reliability

WEIGHTS = dict(zip(SCORE_KEYS, (20, 20, 15, 15, 15, 5, 5, 5)))
LABELS = dict(zip(SCORE_KEYS, ("公司基本面", "產業成長性", "財務健康程度", "競爭優勢",
                              "股價估值合理性", "市場情緒", "技術面", "總體經濟環境")))
POS = ("獲利成長", "營收成長", "創新高", "上漲", "利多", "突破", "強勁", "增長",
       "growth", "surge", "beat", "upgrade", "record profit")
NEG = ("虧損", "營收衰退", "下跌", "利空", "裁員", "衰退", "暴跌", "違約",
       "loss", "decline", "downgrade", "miss", "layoff", "crisis")
NEUTRAL = ("公告", "公布", "法說會", "股東會", "報告", "meeting", "filing", "report")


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
                for n in (5, 20, 60, 120, 240)}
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


def sentiment_score(title):
    lowered = title.casefold()
    p = sum(word in lowered for word in POS)
    n = sum(word in lowered for word in NEG)
    return (p - n) / (p + n) if p + n else 0 if any(w in lowered for w in NEUTRAL) else None


def prepare_events(raw, ai_events=()):
    result, seen_titles, seen_urls = [], set(), set()
    # Prefer researched classifications where the same item is present twice.
    for original in [*ai_events, *raw]:
        row = dict(original)
        title = row.get("title", "").strip()
        key = re.sub(r"[\W_]+", "", title.casefold())
        url = row.get("url", "")
        if not key or key in seen_titles or url and url in seen_urls:
            continue
        if re.search(r"賭博|代操保證|保證獲利|加[LINEline]{4}|guaranteed profit|crypto giveaway", title, re.I):
            continue
        if row.get("kind") == "官方重大公告" and row.get("official") and not row.get("sentiment"):
            row["score"] = None
        else:
            s = sentiment_score(title)
            label = row.get("sentiment")
            if label in ("正向", "中性", "負向"):
                s = {"正向": 1, "中性": 0, "負向": -1}[label]
            row["score"] = s
            row["sentiment"] = ("未評估" if s is None else "正向" if s > 0 else
                                "負向" if s < 0 else "中性")
        if not row.get("impact"):
            row["impact"] = {"官方重大公告": 3, "財務及營運消息": 3, "政策與總體經濟": 3,
                             "產業趨勢": 2, "法人及分析師觀點": 2,
                             "尚未證實的市場傳聞": 1, "投資社群討論": 1}.get(row.get("kind"), 1)
            row["impact_method"] = "類型初估"
        if row.get("level") not in ("L1", "L2", "L3"):
            row["level"] = "L2" if row["impact"] >= 3 else "L1"
        row.setdefault("horizon", "待評估")
        row.setdefault("priced_in", "未知")
        result.append(row)
        seen_titles.add(key)
        if url:
            seen_urls.add(url)
    return sorted(result, key=lambda r: r.get("published") or "", reverse=True)


def sentiment(events, today=None):
    today = today or date.today()
    windows = {}
    daily = defaultdict(list)
    for row in events:
        try:
            day = date.fromisoformat((row.get("published") or "")[:10])
        except ValueError:
            continue
        if row.get("score") is not None and today - timedelta(days=89) <= day <= today:
            daily[day.isoformat()].append(row["score"])
    for days in (7, 30, 90):
        samples = [s for day, values in daily.items()
                   if date.fromisoformat(day) >= today - timedelta(days=days - 1) for s in values]
        idx = 100 * mean(samples) if len(samples) >= 5 else None
        label = ("未評估" if idx is None else "高度樂觀" if idx >= 60 else
                 "偏向樂觀" if idx >= 20 else "高度悲觀" if idx <= -60 else
                 "偏向悲觀" if idx <= -20 else "中性")
        counts = Counter("正向" if s > 0 else "負向" if s < 0 else "中性" for s in samples)
        windows[str(days)] = {"count": len(samples), "index": idx, "label": label,
                             "reliability": reliability(len(samples)),
                             "counts": {k: counts[k] for k in ("正向", "中性", "負向")}}
    heat = {}
    topics = Counter()
    for days in (7, 30, 90):
        selected = [e for e in events if e.get("published") and
                    today - timedelta(days=days-1) <= date.fromisoformat(e["published"][:10]) <= today]
        heat[str(days)] = {"count": len(selected),
                           "official": sum(bool(e.get("official")) for e in selected),
                           "unconfirmed": sum(e.get("kind") in ("投資社群討論", "尚未證實的市場傳聞")
                                              for e in selected)}
        if days == 30:
            topics.update(e.get("kind", "一般新聞") for e in selected)
    return {"windows": windows, "heat": heat, "topics": dict(topics.most_common()),
            "daily": [{"date": d, "index": 100 * mean(v) if len(v) >= 5 else None, "count": len(v)}
                                           for d, v in sorted(daily.items())],
            "method": "去重後標題詞典或 AI 分類等權平均，分數乘以 100；無法分類者排除。"
                      "每期不足 5 筆不評價，5～19 筆低可信度，20～49 筆中等，50 筆以上仍需核對來源分布。"
                      "可信度僅依筆數分級。影響程度未經 AI 評估時依新聞類型初估。樣本為搜尋結果，非市場全體。"}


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
        if a and b and a["period"] == b["period"] and a.get("start") == b.get("start") and b["value"]:
            derived[label] = {"value": 100 * a["value"] / b["value"], "unit": "%", "period": a["period"],
                              "evidence": a["evidence"], "method": numerator + " / " + denominator}
    a, b = current.get("operating_cash_flow"), current.get("capex")
    if a and b and a["period"] == b["period"] and a.get("start") == b.get("start") and a["unit"] == b["unit"]:
        derived["free_cash_flow"] = {"value": a["value"] - abs(b["value"]), "unit": a["unit"],
                                     "period": a["period"], "evidence": a["evidence"],
                                     "method": "營業現金流減購置不動產廠房設備"}
    income, equity = current.get("net_income_ytd"), current.get("parent_equity")
    if (income and equity and income["period"] == equity["period"] and equity["value"] > 0
            and re.fullmatch(r"\d{4}-Q[1-4]", income["period"])):
        quarter = int(income["period"][-1])
        derived["roe_annualized"] = {"value": income["value"] * 4 / quarter / equity["value"] * 100,
            "unit": "%", "period": income["period"], "evidence": income["evidence"],
            "method": "累計歸母淨利年化／期末歸母權益，非平均權益 ROE"}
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
                                   "evidence": quarters[-1]["evidence"], "method": "最近四季稀釋 EPS 合計"}
            if ttm > 0:
                derived["pe"] = {"value": price/ttm, "unit": "倍", "period": quarters[-1]["period"],
                                 "evidence": quarters[-1]["evidence"], "method": "最新價格／近四季 EPS"}
        equity, shares = current.get("equity"), current.get("shares")
        if (equity and shares and equity["period"] == shares["period"] and shares["value"] > 0
                and equity["value"] > 0):
            derived["pb"] = {"value": price / (equity["value"]/shares["value"]), "unit": "倍",
                             "period": equity["period"], "evidence": equity["evidence"],
                             "method": "最新價格／每股期末權益"}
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
                "method": "(本期－去年同期) / 去年同期絕對值"}
    return {"latest": current, "derived": derived, "comparisons": comparisons}


def historical_scenarios(prices):
    """Empirical return bands, with a purged expanding-window evaluation."""
    closes = [r["adjusted"] for r in prices]
    output = []
    for months, horizon in ((1, 21), (3, 63), (6, 126), (12, 252), (36, 756)):
        if len(closes) < 2 * horizon + 60:
            continue
        returns = [closes[i + horizon] / closes[i] - 1 for i in range(len(closes) - horizon)]
        if len(returns) < 60:
            continue
        bands = [(name, quantile(returns, lo) * 100, quantile(returns, hi) * 100)
                 for name, lo, hi in (("Bear", .1, .35), ("Base", .35, .65), ("Bull", .65, .9))]
        errors, covered = [], []
        first = max(horizon + 30, int(len(returns) * .7))
        for i in range(first, len(returns), max(21, horizon // 4)):
            # At origin i, only labels ending before i are available.
            training = returns[:max(0, i - horizon)]
            if len(training) < 30:
                continue
            median = quantile(training, .5)
            errors.append(abs(median - returns[i]) * 100)
            covered.append(quantile(training, .1) <= returns[i] <= quantile(training, .9))
        output.append({"months": months, "method": "歷史調整價報酬分位帶",
                       "bands": [{"case": name, "low_return": lo, "high_return": hi}
                                 for name, lo, hi in bands],
                       "samples": len(returns), "overlapping": True,
                       "validation": {"origins": len(errors), "mae_pct": mean(errors) if errors else None,
                                      "coverage": mean(covered) if covered else None}})
    return output


def valuation_stress(price, pe):
    if not price or not pe or price <= 0 or pe <= 0:
        return []
    eps = price / pe
    result = []
    # Explicit hypothetical assumptions, for sensitivity only.
    for months in (1, 3, 6, 12, 36):
        cases = []
        for case, g_low, g_high, m_low, m_high in (
            ("Bear", -.15, -.05, -.25, -.10), ("Base", -.02, .05, -.10, .10),
            ("Bull", .05, .20, .10, .25)):
            lo = eps * (1 + g_low) ** (months / 12) * pe * (1 + m_low)
            hi = eps * (1 + g_high) ** (months / 12) * pe * (1 + m_high)
            cases.append({"case": case, "low_price": lo, "high_price": hi,
                          "low_return": (lo / price - 1) * 100, "high_return": (hi / price - 1) * 100,
                          "assumptions": "年化 EPS 成長 %.0f%%～%.0f%%，本益比變動 %.0f%%～%.0f%%" %
                          (100*g_low, 100*g_high, 100*m_low, 100*m_high), "weight": None})
        result.append({"months": months, "method": "假設性 EPS／本益比敏感度", "bands": cases})
    return result


def scores(fin, tech, mood, ai=None, is_fund=False):
    values = {}
    def set_score(key, value, reason):
        values[key] = {"score": max(0, min(100, value)), "rationale": reason}
    growth = (fin["comparisons"].get("revenue_yoy") or fin["comparisons"].get("revenue_ytd_yoy")
              or fin["latest"].get("monthly_revenue_yoy"))
    if growth and not is_fund:
        set_score("fundamental", 50 + growth["value"], "營收同期成長率 %.1f%%，50 + 成長率" % growth["value"])
    debt = fin["derived"].get("liabilities_ratio")
    if debt and not is_fund:
        set_score("financial", 100 - debt["value"], "權益占資產比率 %.1f%%，金融業適用性有限" % (100-debt["value"]))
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
    for key in SCORE_KEYS:
        values.setdefault(key, {"score": None, "rationale": "資料不足，未評估"})
    coverage = sum(WEIGHTS[k] for k, v in values.items() if v["score"] is not None)
    subtotal = sum(WEIGHTS[k] * v["score"] / 100 for k, v in values.items() if v["score"] is not None)
    total = subtotal if coverage == 100 else None
    label = ("資料不足，無完整總分" if total is None else "研究條件高度正向" if total >= 85 else
             "研究條件偏正向" if total >= 70 else "中性觀察" if total >= 55 else
             "風險偏高" if total >= 40 else "高度風險")
    return {"items": values, "coverage": coverage, "weighted_points": subtotal, "total": total, "label": label}
