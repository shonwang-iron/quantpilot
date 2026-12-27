"""Read-only teaching exercises. No catalog, order service, provider or study writes."""
from math import sin
from statistics import fmean

from ..quant.execution import rules
from ..quant.strategies import LABELS, factors, hybrid
from ..quant.strategies.technical import Indicator
from . import backtests, decision, market, quality, sessions


def integer(data, key, default, lo, hi):
    value = data.get(key, default)
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f"{key} 必須是 {lo} 至 {hi} 的整數")
    return value


def indicators(data):
    n = integer(data, "period", 14, 4, 40)
    count = integer(data, "count", 60, 1, 120)
    trend = data.get("trend", True)
    if type(trend) is not bool:
        raise ValueError("請選擇趨勢或盤整")
    cfg = dict(fast=n//2, slow=n, signalDays=3, rsiDays=n, bandDays=n, bandWidth=2,
               lookback=n, skip=0)
    series = {key:Indicator(key, cfg) for key in ("ma","rsi","macd","bands","momentum")}
    prices = [round(100 + (i*.35 if trend else 0) + 3*sin(i*.55), 2) for i in range(count)]
    volumes = [1000 + 100*(i%7) for i in range(count)]
    for price in prices:
        values = {k:obj.push(price, None) for k,obj in series.items()}
    values["volume"] = dict(value=volumes[-1], threshold=fmean(volumes[-n:])) if count >= n else {}
    return dict(prices=prices, values=values, period=n)


def practice(data):
    name = data.get("strategy")
    if not isinstance(name,str) or name not in LABELS:
        raise ValueError("請指定學堂策略")
    cfg = dict(strategies=[name], fast=3, slow=8, rsiDays=6, signalDays=3, bandDays=8,
               bandWidth=1.5, lookback=8, skip=0, duration=10,
               allocation=integer(data,"allocation",60,1,100))
    cfg["hybrids"] = hybrid.configure(cfg)
    dates = ["2025-01-02"]
    for _ in range(74):
        dates.append(sessions.next_session(dates[-1],"TW"))
    bars = []
    volume = integer(data,"volume",100000,0,1000000)
    for i, stamp in enumerate(dates):
        close = round(100+8*sin(i*.4)+.08*i,2)
        bars.append(dict(date=stamp, open=close-1, high=close+1, low=close-2, close=close,
                         volume=volume))
    history, bars = bars[:15], bars[15:]
    dates = dates[15:]
    actions = [dict(kind="dividends", ex_date=dates[12], payment_date=dates[18], amount=2)]
    events = rules.events(actions, dates, "TWD")
    # Inject disclosed synthetic signals, not fictional filings, news or fitted forecasts.
    series = {}
    for i,d in enumerate(dates):
        on = i%16 < 8
        series[d] = dict(value=1 if on else -1, buy=on, sell=not on, source="合成",
                         reason="合成條件成立" if on else "合成條件失效")
    evidence = {k:series for k in ("growth","value","mood","cycle")}
    if name == "cycle":
        evidence[name] = {d:series[d] for d in dates[::8]}
    if name in hybrid.LABELS:
        evidence[name] = hybrid.compile_tree(name,cfg,evidence,history,bars,events)
    if name == factors.NAME:
        evidence[name] = {d:factors.combine(dict.fromkeys(factors.WEIGHTS, r),30)
                          for d,r in series.items()}
    rule = dict(market="TW", product="股票", effective=dates[0], lot=1, settlement=2,
                participation_pct=10, rounding="half_up", slippage_bps=integer(data,"slip",5,0,100),
                buy_bps=10, sell_bps=10, buy_minimum=1, sell_minimum=1, buy_tax_bps=0, sell_tax_bps=30)
    settings = dict(research_only=True, price_basis="raw", initial=100000, decimals=2,
                    monthly=10000, day=10, rules=[rule])
    spec = dict(asset=dict(market="TW",symbol="DEMO",type="股票",currency="TWD"),
                history=history, bars=bars, events=events, actions=actions, evidence=evidence, settings=settings)
    result = backtests.evaluate(spec,name,cfg,lambda _:None)
    return {k:result[k] for k in ("strategy","orders","fills","skipped","indicators")}


def evidence(folder):
    """Only return dated evidence from the selected local report."""
    report, fingerprint = decision.snapshot(folder)
    asset, cutoff = report["asset"], report["date"]
    data = (report.get("research") or {}).get("data") or {}
    refs = []
    fund = data.get("fund") or {}
    candidates = [(r.get("metric"),r.get("period"),r.get("filed"),r.get("evidence") or {})
                  for r in data.get("facts") or [] if r.get("metric") in ("eps","revenue","cashflow","equity")]
    for name, row in (("基金資料",fund.get("evidence")),("持股",fund.get("holdings_evidence")),
                      ("費用",(fund.get("profile") or {}).get("evidence")),("日線",market.evidence(data))):
        if row:
            candidates.append((name,row.get("event_date"),None,row))
    for name, period, filed, row in candidates:
        published = max(filed or "",row.get("published") or "")
        url = row.get("url")
        if (not decision.safe_url(url) or not quality.day(published) or published > cutoff
                or period and period > cutoff):
            continue
        refs.append(dict(name=name,period=period,date=published,url=url))
    bars = [r for r in data.get("prices") or [] if quality.day(r.get("date")) and r["date"] <= cutoff]
    quote = report.get("quality") or {}
    last = None
    if bars and not quote.get("blocks") and not quote.get("partial"):
        bar = max(bars,key=lambda r:r["date"])
        if (bar["date"] == quote.get("date")
                and all(quality.positive(bar.get(k)) for k in ("open","high","low","close"))
                and bar["low"] <= min(bar["open"],bar["close"]) <= max(bar["open"],bar["close"]) <= bar["high"]):
            last = {k:bar.get(k) for k in ("date","open","high","low","close","volume")}
    return dict(key=folder.parent.name,stamp=folder.name,date=cutoff,type=asset["type"],
                currency=asset["currency"],fingerprint=fingerprint,bar=last,
                sources=sorted(refs,key=lambda r:r["date"],reverse=True)[:8],
                cards=[c for c in decision.conclusions(report) if c["group"]=="研究重點"])


def exchange(data):
    if data.get("op") == "indicators":
        return indicators(data)
    if data.get("op") == "practice":
        return practice(data)
    raise ValueError("不支援的練習")
