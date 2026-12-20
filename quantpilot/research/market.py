"""Read-only, point-in-time price windows and dashboard metrics."""

import calendar
from datetime import date, timedelta

from math import sqrt
from statistics import pstdev

from . import sessions
from .analysis import latest_facts
from .quality import day, positive

MONTHS = (1, 3, 6, 12, 36, 60)
WARMUP = 239
GAP = "官方收盤日缺少對應日線"


def months_before(end, months):
    year, zero = divmod(end.year * 12 + end.month - 1 - months, 12)
    return date(year, zero+1, min(end.day, calendar.monthrange(year, zero+1)[1]))


def evidence(data):
    return next((s for s in data.get("sources", []) if s.get("kind") == "價格"
                 and "日線" in s.get("title", "") and s.get("series") != "benchmark"
                 and (s.get("series") == "history" or "%5E" not in s.get("url", "").upper())), {})


def history_only(rows, check):
    # Earlier candles remain useful when the official quote is newer. Do not pass them to models.
    return rows if not check["blocks"] or check["blocks"] == [GAP] else []


def price_window(rows, months, basis, ref, is_index=False):
    if months not in MONTHS or basis not in ("close", "adjusted"):
        raise ValueError("請選擇有效的期間與價格口徑")
    if is_index and basis != "close":
        raise ValueError("指數僅提供點位")
    result = dict(months=months, basis=basis, rows=[], warmup=[], partial=True, actions=[])
    if not rows:
        return result
    end = date.fromisoformat(rows[-1]["date"])
    start = months_before(end, months).isoformat()
    i = next(j for j, r in enumerate(rows) if r["date"] >= start)
    def bar(r):
        factor = r["adjusted"]/r["close"] if basis == "adjusted" else 1
        ohlc = [r[k]*factor if positive(r.get(k)) else None for k in ("open", "high", "low", "close")]
        return [r["date"], *ohlc, r.get("volume")]
    return dict(result, start=start, end=end.isoformat(), partial=rows[0]["date"] > start,
                rows=[bar(r) for r in rows[i:]],
                warmup=[[r["date"], r[basis]] for r in rows[max(0, i-WARMUP):i]],
                actions=[a for a in ref.get("actions", []) if start <= a["date"] <= end.isoformat()])


def returns(rows, field, region):
    if not rows:
        return {}
    end = date.fromisoformat(rows[-1]["date"])
    cutoffs = {str(n): end - timedelta(days=n) for n in (7, 30, 90)}
    cutoffs.update(ytd=date(end.year - 1, 12, 31), year=months_before(end, 12))
    result = {}
    for key, cutoff in cutoffs.items():
        base = next((r for r in reversed(rows) if r["date"] <= cutoff.isoformat()
                     and sessions.verified(r["date"], region)), None)
        if base and (cutoff-date.fromisoformat(base["date"])).days <= 7:
            result[key] = dict(value=(rows[-1][field]/base[field]-1)*100, start=base["date"])
    return result


def overview(asset, data, rows, check, model, today):
    """Only use aligned observations in latest metrics. Do not fill gaps with zeros."""
    is_index = asset["type"] == "指數"
    ref = evidence(data)
    result = dict(timezone=ref.get("timezone") or ("Asia/Taipei" if asset["market"] == "TW"
                                                  else "America/New_York"),
                  unit=asset["currency"], source=ref.get("source"), link=ref.get("url"),
                  obtained=ref.get("obtained"), start=rows[0]["date"] if rows else None,
                  end=check["alignedDate"], returns={}, valuation={},
                  backfills=[{"date": s.get("event_date"), "url": s["url"]} for s in data.get("sources", [])
                             if s.get("series") == "backfill" and s.get("url")])
    result["references"] = [
        {k: s.get(k) for k in ("title", "source", "url", "published", "event_date", "obtained", "official")}
        for s in data.get("sources", []) if s.get("kind") == "價格" and s.get("url")]
    facts = latest_facts([f for f in data.get("facts", []) if (f.get("filed") or "") <= today
                          and (f.get("period") or "") <= (check["date"] or today)])
    cards = result["valuation"]
    if asset["type"] == "ETF":
        flow = (data.get("fund") or {}).get("flow") or {}
        ref_flow = flow.get("evidence") or {}
        stamp = day(ref_flow.get("published"))
        if stamp and stamp <= (check["date"] or today) and all(positive(flow.get(k)) for k in ("nav", "outstanding_units")):
            cards["size"] = [flow["nav"]*flow["outstanding_units"], stamp, "每單位淨值 × 同日單位數"]
    elif asset["type"] == "股票":
        shares = facts.get("shares", {})
        if (positive(shares.get("value")) and shares.get("unit") in ("shares", "股") and
                shares.get("period") == check["date"] and positive(check["price"])):
            cards["size"] = [shares["value"]*check["price"], check["date"], "同日流通股數 × 收盤價"]
        yield_row = facts.get("dividend_yield", {})
        if yield_row.get("unit") == "%" and yield_row.get("period") == check["date"]:
            cards["yield"] = [yield_row["value"], yield_row["period"], "來源揭露殖利率"]
        pe = model.get("multiples", {}).get("pe", {}).get("current")
        if positive(pe) and not check["blocks"] and check["pe_ok"]:
            cards["pe"] = [pe, check["date"], "估值模型"]
    if check["blocks"] or not rows:
        return result
    end = date.fromisoformat(rows[-1]["date"])
    result["returns"] = {"close": returns(rows, "close", asset["market"])}
    if not is_index:
        result["returns"]["adjusted"] = returns(rows, "adjusted", asset["market"])
    if len(rows) >= 2 and sessions.continuous(rows[-2], rows[-1], asset["market"]):
        result["change"] = 100*(check["price"]/rows[-2]["close"]-1)
        result["previous"] = rows[-2]["date"]
    start = (end - timedelta(weeks=52)).isoformat()
    sample = [r for r in rows if r["date"] > start]
    result["rangeStart"] = sample[0]["date"]
    if rows[0]["date"] <= start and len(sample) >= 200 and all(
            positive(r.get("low")) and positive(r.get("high")) and r["low"] <= r["close"] <= r["high"]
            for r in sample):
        result["range"] = [min(r["low"] for r in sample), max(r["high"] for r in sample)]
    if len(sample) >= 21:
        closes = [r["adjusted"] for r in sample]
        daily = [b["adjusted"]/a["adjusted"] - 1 for a, b in zip(sample, sample[1:])
                 if sessions.continuous(a, b, asset["market"])]
        peak, worst = closes[0], 0
        for value in closes:
            peak = max(peak, value)
            worst = min(worst, value/peak-1)
        result["drawdown"] = worst*100
        if len(daily) >= 20:
            result.update(volatility=pstdev(daily)*sqrt(252)*100, riskDays=len(daily)+1)
    return result
