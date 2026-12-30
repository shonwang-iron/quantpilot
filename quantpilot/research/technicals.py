"""Causal overlays for the interactive daily chart. Each output row matches one session."""

from bisect import bisect_left
from collections import defaultdict
from math import isfinite, log, sqrt
from statistics import pstdev

from .analysis import ema
from ..domain.indicators import MACD, VERSION
from . import availability, sessions
from .quality import positive

SPANS = (5, 10, 20, 60, 120, 240)


def markers(dates, events, facts, market="TW"):
    """Keep publication dates. A market holiday maps forward, never to the prior close."""
    by_date = defaultdict(list)
    seen = set()

    def add(stamp, title, kind, source):
        timing = sessions.event_time(dict(source, published=stamp), market)
        effective = timing.get("effective_session")
        if not effective or not dates or not dates[0] <= effective <= dates[-1]:
            return
        stamp = timing["published"]
        key = stamp, source.get("url"), title
        if key not in seen:
            seen.add(key)
            by_date[dates[bisect_left(dates, effective)]].append(dict(**timing,
                date=stamp, title=title, kind=kind, source=source.get("source"), url=source.get("url")))

    for event in events:
        if event.get("level") in ("L2", "L3") or event.get("kind") == "官方重大公告":
            add(event.get("published"), event.get("title"), event.get("level") or "公告", event)
    for fact in facts:
        if fact.get("metric") in ("revenue", "eps", "net_income", "monthly_revenue"):
            add(availability.published(fact), "月營收" if fact["metric"] == "monthly_revenue" else "財報申報",
                "財報", {**fact.get("evidence", {}), **fact})
    return by_date


def directional(rows):
    """Wilder 14-session ATR/ADX and 9-session stochastic KD on adjusted ranges."""
    tr = plus = minus = adx = count = 0
    high_low = []
    prior = None
    k = d = 50
    for row in rows:
        obs = {}
        if (not all(positive(row.get(key)) for key in ("high", "low", "close"))
                or not row["low"] <= row["close"] <= row["high"]):
            tr = plus = minus = adx = count = 0
            prior = None
            high_low.clear()
            k = d = 50
            yield obs
            continue
        close = row["adjusted"]
        hi, lo = (row[key]*close/row["close"] for key in ("high", "low"))
        high_low = high_low[-8:]+[(hi, lo)]
        if len(high_low) == 9:
            top, bottom = max(h for h, _ in high_low), min(l for _, l in high_low)
            raw = 100*(close-bottom)/(top-bottom) if top > bottom else 50
            k = (2*k+raw)/3
            d = (2*d+k)/3
            obs.update(k=k, d=d)
        if prior:
            count += 1
            up, down = hi-prior[0], prior[1]-lo
            weight = min(count, 14)
            tr += (max(hi, prior[2])-min(lo, prior[2])-tr)/weight
            plus += ((up if up > max(0, down) else 0)-plus)/weight
            minus += ((down if down > max(0, up) else 0)-minus)/weight
            if count >= 14:
                obs["atr"] = tr
                dx = 100*abs(plus-minus)/(plus+minus) if plus+minus else 0
                adx += (dx-adx)/min(count-13, 14)
                if count >= 27:
                    obs["adx"] = adx
        prior = hi, lo, close
        yield obs


def timeline(rows, events=(), facts=(), market="TW", *, indicator_version=VERSION):
    news = markers([r["date"] for r in rows], events, facts, market)
    result = []
    start = 0
    for i in range(1, len(rows)):
        if not sessions.continuous(rows[i-1], rows[i], market):
            result.extend(_segment(rows[start:i], news, indicator_version))
            start = i
    if rows:
        result.extend(_segment(rows[start:], news, indicator_version))
    return result


def rsi_series(prices, length):
    """Wilder smoothing within one continuous segment, without rounding intermediate values."""
    gain = loss = 0
    for i, price in enumerate(prices):
        if i:
            delta = price-prices[i-1]
            n = min(i, length)
            gain = (gain*(n-1)+max(delta, 0))/n
            loss = (loss*(n-1)+max(-delta, 0))/n
        yield (100*gain/(gain+loss) if gain+loss else 50) if i >= length else None


def workspace_rsi(rows, market, lengths):
    """Warm up before pagination. Never carry a prior segment through a session gap."""
    start = 0
    for i in range(1, len(rows)+1):
        if i < len(rows) and sessions.continuous(rows[i-1], rows[i], market):
            continue
        prices = [row["adjusted"] for row in rows[start:i]]
        for values in zip(*(rsi_series(prices, n) for n in lengths)):
            yield dict(zip(lengths, values))
        start = i


def _segment(rows, news, version=VERSION):
    prices = [r["adjusted"] for r in rows]
    volumes = [r.get("volume") for r in rows]
    macd = MACD(version=version)
    returns = [log(b/a) for a, b in zip(prices, prices[1:])]
    line = []
    strength = rsi_series(prices, 14)
    smooth = ema(prices, 20)
    ranges = directional(rows)
    obv = 0
    for i, price in enumerate(prices):
        stamp = rows[i]["date"]
        ma = {str(n): sum(prices[i+1-n:i+1])/n for n in SPANS if i+1 >= n}
        rsi = next(strength)
        flags = []
        t = dict(date=stamp, ma=ma, rsi=rsi, flags=flags, events=news.get(stamp, []), **next(ranges))
        if i >= 19:
            spread = 2*pstdev(prices[i-19:i+1])
            t.update(ema20=smooth[i], upper=ma["20"]+spread, lower=ma["20"]-spread)
        if type(volumes[i]) in (int, float) and isfinite(volumes[i]) and volumes[i] >= 0:
            if obv is None:
                obv = 0
            elif i:
                obv += volumes[i]*((price > prices[i-1])-(price < prices[i-1]))
            t["obv"] = obv
        else:
            obv = None
        point = macd.push(prices[i])
        if point is not None:
            t.update(dif=point[0], signal=point[1], histogram=point[2], macd_version=version)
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
