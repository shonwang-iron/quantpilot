"""Causal overlays for the interactive daily chart. Each output row matches one session."""

from bisect import bisect_left
from collections import defaultdict
from math import isfinite, log, sqrt
from statistics import pstdev

from .analysis import ema
from .quality import day

SPANS = (5, 10, 20, 60, 120, 240)


def markers(dates, events, facts):
    """Keep publication dates. A market holiday maps forward, never to the prior close."""
    by_date = defaultdict(list)
    seen = set()

    def add(stamp, title, kind, source):
        if not day(stamp) or not dates or not dates[0] <= stamp <= dates[-1]:
            return
        key = stamp, source.get("url"), title
        if key not in seen:
            seen.add(key)
            by_date[dates[bisect_left(dates, stamp)]].append(dict(
                date=stamp, title=title, kind=kind, source=source.get("source"), url=source.get("url")))

    for event in events:
        if event.get("level") in ("L2", "L3") or event.get("kind") == "官方重大公告":
            add((event.get("published") or "")[:10], event.get("title"), event.get("level") or "公告", event)
    for fact in facts:
        if fact.get("metric") in ("revenue", "eps", "net_income", "monthly_revenue"):
            add(fact.get("filed"), "月營收" if fact["metric"] == "monthly_revenue" else "財報申報",
                "財報", fact.get("evidence", {}))
    return by_date


def timeline(rows, events=(), facts=()):
    prices = [r["adjusted"] for r in rows]
    volumes = [r.get("volume") for r in rows]
    dates = [r["date"] for r in rows]
    news = markers(dates, events, facts)
    dif = [a-b for a, b in zip(ema(prices, 12), ema(prices, 26))]
    signal = ema(dif, 9)
    returns = [log(b/a) for a, b in zip(prices, prices[1:])]
    line = []
    gain = loss = 0
    for i, price in enumerate(prices):
        stamp = dates[i]
        ma = {str(n): sum(prices[i+1-n:i+1])/n for n in SPANS if i+1 >= n}
        if i:
            delta = price-prices[i-1]
            gain = (gain*min(i-1, 13)+max(delta, 0))/min(i, 14)
            loss = (loss*min(i-1, 13)+max(-delta, 0))/min(i, 14)
        rsi = (100*gain/(gain+loss) if gain+loss else 50) if i >= 14 else None
        flags = []
        t = dict(date=stamp, ma=ma, rsi=rsi, flags=flags, events=news.get(stamp, []))
        if i >= 34:
            t.update(dif=dif[i], signal=signal[i], histogram=dif[i]-signal[i])
        if i >= 20:
            prior = prices[i-20:i]
            t.update(support=min(prior), resistance=max(prior),
                     volatility=100*sqrt(252)*pstdev(returns[i-20:i]))
            if price < t["support"]:
                flags.append("跌破支撐")
            window = volumes[i-20:i+1]
            if all(type(x) in (int, float) and isfinite(x) and x >= 0 for x in window):
                avg = sum(window[:-1])/20
                if price > t["resistance"] and avg and window[-1] >= 1.5*avg:
                    flags.append("放量突破")
                if price > t["resistance"] and sum(window[-5:])/5 < sum(window[-10:-5])/5:
                    flags.append("量價背離")
            if line[-1]["rsi"] <= 30 < rsi:
                flags.append("向上反轉候選")
            if line[-1]["rsi"] >= 70 > rsi:
                flags.append("向下反轉候選")
        if i >= 60:
            prev = line[-1]["ma"]
            if prev["20"] <= prev["60"] and ma["20"] > ma["60"]:
                flags.append("黃金交叉")
            if prev["20"] >= prev["60"] and ma["20"] < ma["60"]:
                flags.append("死亡交叉")
        if i >= 59:
            trend = "上升" if price > ma["20"] > ma["60"] else "下降" if price < ma["20"] < ma["60"] else "盤整"
            t["trend"] = trend
            if ((trend == "上升" and t["histogram"] < 0) or
                    (trend == "下降" and t["histogram"] > 0)):
                flags.append("均線與 MACD 動能相反")
        line.append(t)
    return line


def window(line, bars):
    peak = 0
    out = []
    for t, bar in zip(line[len(line)-len(bars):], bars):
        if t["date"] != bar[0]:
            raise ValueError("技術指標與交易日不符")
        peak = max(peak, bar[4])
        out.append(dict(t, drawdown=100*(bar[4]/peak-1)))
    return out
