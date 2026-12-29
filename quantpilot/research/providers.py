"""Public data adapters. Every failure is surfaced to the report."""

import csv
import io
import json
import math
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timezone, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..infra import policy
from .instruments import benchmark, resolve_index
from . import sessions
from html.parser import HTMLParser

TW_API = "https://openapi.twse.com.tw/v1/"
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
ALIASES = {
    "台積電": "2330", "台灣積體電路": "2330", "TSMC": "2330",
    "元大台灣50": "0050", "元大台灣卓越50": "0050", "聯發科": "2454",
    "NVIDIA": "NVDA", "輝達": "NVDA", "Apple": "AAPL", "蘋果": "AAPL",
    "SPDR S&P 500 ETF": "SPY",
}
US_ETFS = {"IVV": "iShares Core S&P 500 ETF", "SPY": "State Street SPDR S&P 500 ETF Trust",
           "QQQ": "Invesco QQQ Trust", "VOO": "Vanguard S&P 500 ETF"}


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def number(value):
    try:
        result = float(str(value).replace(",", "").replace("%", "").strip())
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


def roc_date(value):
    value = re.sub(r"\D", "", str(value or ""))
    if len(value) == 8:
        try:
            return date(int(value[:4]), int(value[4:6]), int(value[6:])).isoformat()
        except ValueError:
            return None
    if len(value) == 7:
        try:
            return date(int(value[:3]) + 1911, int(value[3:5]), int(value[5:])).isoformat()
        except ValueError:
            pass
    return None


def evidence(title, url, source, published=None, event_date=None, official=False,
             kind="資料", summary="", **extra):
    return {"title": title, "url": url, "source": source, "published": published,
            "event_date": event_date, "obtained": utcnow(), "official": official,
            "confidence": "高" if official else "待核實", "kind": kind,
            "summary": summary, **extra}


class Client:
    def __init__(self, progress=None, *, approval=None):
        self.approval = approval or policy.Approval(False)
        self.cooldown = {}
        self.last_sec = 0
        self.fetch_stats = {}
        self.errors = []
        self.cache = {}
        self.progress = progress or (lambda message: None)

    def get(self, url, *, sec=False, finmind=False, finnhub=False, limit=50 * 1024 * 1024):
        host = self.approval.require("market", url, paid=finnhub or finmind and bool(os.getenv("FINMIND_TOKEN")))
        if ((finmind and host != "api.finmindtrade.com") or (sec and host not in ("data.sec.gov", "www.sec.gov"))
                or (finnhub and host != "finnhub.io")):
            raise ValueError("憑證與目的地主機不符")
        if url in self.cache:
            return self.cache[url]
        remaining = self.cooldown.get(host, 0) - time.monotonic()
        if remaining > 0:
            raise policy.RateLimited(math.ceil(remaining))
        agent = os.environ.get("SEC_USER_AGENT", "") if sec else "QuantpilotResearch/1.0"
        if sec and (not agent or "@" not in agent):
            raise ValueError("SEC 資料需設定含聯絡信箱的 SEC_USER_AGENT")
        if sec:
            time.sleep(max(0, .2 - (time.monotonic() - self.last_sec)))
            self.last_sec = time.monotonic()
        headers = {"User-Agent": agent, "Accept": "*/*", "Accept-Encoding": "identity"}
        if finmind and os.environ.get("FINMIND_TOKEN"):
            headers["Authorization"] = "Bearer " + os.environ["FINMIND_TOKEN"]
        request = urllib.request.Request(url, headers=headers)
        if finnhub:
            if not url.startswith("https://finnhub.io/api/v1/stock/") or not os.getenv("FINNHUB_API_KEY"):
                raise ValueError("Finnhub 來源或權限不符")
            request.add_unredirected_header("X-Finnhub-Token", os.environ["FINNHUB_API_KEY"])
        # Count only actual attempts. Discard URL paths, parameters and credentials.
        stats = self.fetch_stats.setdefault(host, dict(attempts=0, received=0, lastReceived=None))
        stats["attempts"] += 1
        try:
            with policy.open_request(request, timeout=25) as response:
                content = response.read(limit + 1)
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code == 429:
                delay = policy.retry_seconds((exc.headers or {}).get("Retry-After"))
                self.cooldown[host] = time.monotonic()+delay
                raise policy.RateLimited(delay) from None
            raise ValueError("公開來源回應錯誤，請核對使用權限") from None
        if len(content) > limit:
            raise ValueError("來源資料超過大小限制")
        if content:
            stats["received"] += 1
            stats["lastReceived"] = utcnow()
        self.cache[url] = content
        return content

    def json(self, url, **kwargs):
        return json.loads(self.get(url, **kwargs).decode("utf-8-sig"))

    def attempt(self, label, fn, default=None):
        started = time.monotonic()
        self.progress("正在取得 " + label + "…")
        try:
            result = fn()
        except (OSError, ValueError, KeyError, TypeError, IndexError, ET.ParseError,
                zipfile.BadZipFile) as exc:
            reason = str(exc) if isinstance(exc, policy.RateLimited) else "無法取得或驗證資料"
            self.errors.append(label + "：" + reason)
            self.progress(label + " 無法取得　%.1fs" % (time.monotonic() - started))
            return default
        self.progress(label + " 完成　%.1fs" % (time.monotonic() - started))
        return result


def resolve(query, client):
    text = query.strip()
    index = resolve_index(text)
    if index:
        return index
    if text.startswith("^") or text.upper().startswith("IDX."):
        raise ValueError("尚未支援此指數，請使用 ^TWII、^GSPC、^IXIC、^SOX 或 ^DJI")
    for alias, symbol in sorted(ALIASES.items(), key=lambda p: -len(p[0])):
        names = (alias, alias + " " + symbol, symbol + " " + alias)
        if text.casefold() in {s.casefold() for s in names}:
            text = symbol
            break
    text = re.sub(r"\.(TW|TWO|US)$", "", text, flags=re.I).upper()
    if re.search(r"[\u4e00-\u9fff]", text):
        funds = client.attempt("台灣基金名稱查詢", lambda: client.json(TW_API + "opendata/t187ap47_L"), [])
        matches = [r for r in funds if text in
                   (r.get("基金簡稱", "").upper(), r.get("基金中文名稱", "").upper(),
                    r.get("基金英文名稱", "").upper())]
        if not matches:
            rows = client.attempt("台灣公司名稱查詢", lambda: client.json(TW_API + "opendata/t187ap05_L"), [])
            matches = [{"基金代號": r["公司代號"]} for r in rows
                       if r.get("公司名稱", "").upper() == text]
        if len(matches) != 1:
            raise ValueError("無法唯一辨識標的，請輸入市場代號，例如 2330 或 AAPL")
        text = matches[0]["基金代號"]
    if re.fullmatch(r"\d{4,6}[A-Z]?", text):
        funds = client.attempt("台灣 ETF 清單", lambda: client.json(TW_API + "opendata/t187ap47_L"), [])
        fund = next((r for r in funds if r.get("基金代號") == text), None)
        revenue = client.attempt("台灣公司清單", lambda: client.json(TW_API + "opendata/t187ap05_L"), [])
        company = next((r for r in revenue if r.get("公司代號") == text), None)
        name = (fund or {}).get("基金簡稱") or (company or {}).get("公司名稱") or text
        return {"symbol": text, "name": name, "market": "TW", "currency": "TWD",
                "sector": (company or {}).get("產業別"),
                "type": "ETF" if fund else "股票" if company else "待確認", "fund": fund}
    if text in US_ETFS:
        return {"symbol": text, "name": US_ETFS[text], "market": "US",
                "currency": "USD", "type": "ETF", "fund": None}
    mapping = client.attempt("SEC 代號查詢", lambda: client.json(SEC_TICKERS, sec=True), {})
    def company_name(value):
        return re.sub(r"\s+(CORP(ORATION)?|INC(ORPORATED)?|LTD|PLC|CO)\.?$", "", value.upper()).strip()
    exact = [r for r in mapping.values() if r.get("ticker", "").upper() == text]
    candidates = exact or [r for r in mapping.values() if company_name(r.get("title", "")) == company_name(text)]
    if len(candidates) > 1:
        raise ValueError("名稱對應多個代號，請指定 " + "、".join(r["ticker"] for r in candidates[:8]))
    found = next(iter(candidates), None)
    if found:
        text = found["ticker"].upper()
    elif not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,14}", text) or len(text) > 5:
        search = ("https://query1.finance.yahoo.com/v1/finance/search?" +
                  urllib.parse.urlencode({"q": query, "quotesCount": 6, "newsCount": 0}))
        quotes = client.attempt("美股名稱查詢", lambda: client.json(search).get("quotes", []), [])
        matches = [q for q in quotes if q.get("quoteType") in ("EQUITY", "ETF") and
                   (q.get("symbol", "").upper() == text or
                    company_name(q.get("longname") or q.get("shortname") or "") == company_name(text))]
        if len(matches) > 1:
            raise ValueError("名稱對應多個代號，請指定 " + "、".join(q["symbol"] for q in matches))
        if len(matches) == 1:
            q = matches[0]
            return {"symbol": q["symbol"], "name": q.get("longname") or q.get("shortname") or q["symbol"],
                    "market": "US", "currency": "USD", "type": "ETF" if q["quoteType"] == "ETF" else "股票",
                    "fund": None}
        if " " in text or len(text) > 10:
            raise ValueError("無法唯一辨識美股名稱，請使用交易代號")
    if not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,14}", text):
        raise ValueError("不支援的代號")
    return {"symbol": text, "name": (found or {}).get("title", text),
            "market": "US", "currency": "USD", "type": "股票" if found else "待確認",
            "cik": (found or {}).get("cik_str"), "fund": None}


def yahoo_prices(asset, client, *, retry=False, window=None):
    ticker = asset.get("ticker") or asset["symbol"] + (".TW" if asset["market"] == "TW" else "")
    host = "query2" if retry else "query1"
    period = "range=10y"
    if window:
        first, last = window
        begin = sessions.boundary(first, asset["market"], close=False)
        end = sessions.boundary(last, asset["market"])
        period = f"period1={int(begin.timestamp())}&period2={int(end.timestamp())+1}"
    url = (f"https://{host}.finance.yahoo.com/v8/finance/chart/" +
           urllib.parse.quote(ticker) + "?"+period+"&interval=1d&events=div%2Csplits")
    result = client.json(url)["chart"]["result"][0]
    meta = result["meta"]
    if window and (not meta.get("currency") or not meta.get("symbol")):
        raise ValueError("區間行情缺代號或幣別")
    if meta.get("currency") and meta["currency"] != ("TWD" if asset["market"] == "TW" else "USD"):
        raise ValueError("行情幣別與市場不符")
    if meta.get("symbol") and meta["symbol"].upper() != ticker.upper():
        raise ValueError("日線來源與要求的代號不符")
    if asset.get("type") == "指數" and meta.get("instrumentType") not in (None, "INDEX"):
        raise ValueError("指數類型不符")
    zone = meta.get("exchangeTimezoneName") or ("Asia/Taipei" if asset["market"] == "TW" else "America/New_York")
    try:
        tz = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        tz = timezone(timedelta(seconds=meta.get("gmtoffset", 28800 if asset["market"] == "TW" else -18000)))
    if meta.get("instrumentType") == "ETF":
        asset["type"] = "ETF"
    elif meta.get("instrumentType") == "EQUITY" and asset.get("type") == "待確認":
        asset["type"] = "股票"
    if asset["name"] == asset["symbol"]:
        asset["name"] = meta.get("longName") or meta.get("shortName") or asset["name"]
    q = result["indicators"]["quote"][0]
    adj = (result["indicators"].get("adjclose") or [{}])[0].get("adjclose") or []
    rows, missing = [], []
    intraday = None
    session = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    now = time.time()
    for i, stamp in enumerate(result.get("timestamp") or []):
        day = datetime.fromtimestamp(stamp, tz).date().isoformat()
        close = number(q["close"][i])
        if close is None or close <= 0:
            if not (session.get("start", 0) <= stamp and now < session.get("end", 0)):
                missing.append(day)
            continue
        adjusted = number(adj[i]) if i < len(adj) else None
        if session.get("start", 0) <= stamp and now < session.get("end", 0):
            intraday = {"date": day, "price": close}
            continue
        index = asset.get("type") == "指數"
        rows.append({"date": day, "close": close, "adjusted": close if index else adjusted or close,
                     "unadjusted": not index and (adjusted is None or adjusted <= 0),
                     "volume": number(q["volume"][i]),
                     "open": number(q["open"][i]), "high": number(q["high"][i]),
                     "low": number(q["low"][i])})
    if not rows:
        raise ValueError("無價格資料")
    actions = []
    for kind in ("splits", "dividends"):
        for event in (result.get("events", {}).get(kind) or {}).values():
            if not event.get("date"):
                continue
            stamp = datetime.fromtimestamp(event["date"], tz).date().isoformat()
            actions.append(dict(date=stamp, kind=kind, value=event.get("splitRatio") or event.get("amount")))
    return rows, evidence("歷史日線", url, "Yahoo Finance（非官方）",
                          rows[-1]["date"], rows[-1]["date"], kind="價格", intraday=intraday,
                          timezone=zone, actions=actions, missing=missing, series="history")


def exchange_bar(asset, client, rows, source, target, quote):
    """Recover a recent null daily bar only on a demonstrably unscaled price basis."""
    from .quality import positive
    before = [r for r in rows if r["date"] < target]
    after = [r for r in rows if r["date"] > target]
    if (asset["market"] != "TW" or not before or not after or "actions" not in source
            or not sessions.continuous(before[-1], {"date": target}, "TW")
            or not sessions.continuous({"date": target}, after[0], "TW")
            or target not in source.get("missing", [])
            or any(r.get("unadjusted") or r["adjusted"] != r["close"] for r in (before[-1], after[0]))
            or (date.fromisoformat(after[0]["date"])-date.fromisoformat(before[-1]["date"])).days > 7
            or any(a["date"] > before[-1]["date"] for a in source["actions"])):
        raise ValueError("缺少可核對的還原因子，未併入交易所日線")
    bars, ref = tw_history(asset, client, months=1, asof=date.fromisoformat(target))
    bar = next((r for r in bars if r["date"] == target), None)
    if (not bar or not all(positive(bar.get(k)) for k in ("open", "high", "low", "close", "volume"))
            or not bar["low"] <= min(bar["open"], bar["close"]) <= max(bar["close"], bar["open"]) <= bar["high"]
            or (target == quote.get("date") and not math.isclose(bar["close"], quote["price"]))):
        raise ValueError("交易所日線無法與官方報價核對")
    # The adjusted value is derived, not an independently published adjusted close.
    bar.update(unadjusted=False, adjusted=bar["close"], adjustment_basis="unit_factor", source=ref["url"])
    note = "交易所開高低收與成交量。前後日還原因子均為 1 且來源未列期間除息或分割，還原價依因子 1 推算。"
    ref.update(title="交易所補取日線", series="backfill", event_date=target, published=target, summary=note)
    return bar, ref


def reconcile_history(asset, data, client):
    """Prefer a full replacement series, then check a bounded exchange gap."""
    from .quality import day, positive, clean
    quote = data.get("quote") or {}
    old = data.get("prices", [])
    target = day(quote.get("date")) if quote else (old[-1]["date"] if old else None)
    if not target or target > date.today().isoformat() or (quote and not positive(quote.get("price"))):
        return
    from .market import evidence as history_reference
    original = history_reference(data)
    market = asset["market"]
    observed = [r for r in old if r["date"] <= target]
    gaps = sorted({d for d in original.get("missing", []) + sessions.audit(observed, market)["latest"]
                   if d <= target and (date.fromisoformat(target) - date.fromisoformat(d)).days <= 7
                   and sessions.verified(d, market)})
    if any(row["date"] == target for row in old) and not gaps:
        return
    def aligned():
        rows, ref = yahoo_prices(dict(asset), client, retry=True)
        rows, issues = clean(rows, date.today().isoformat())
        supplements = []
        for stamp in sorted(set(gaps + [target])):
            if not any(r["date"] == stamp for r in rows):
                if not quote:
                    raise ValueError("重取後仍缺開市日行情")
                bar, exchange = exchange_bar(asset, client, rows, ref, stamp, quote)
                rows.append(bar)
                rows.sort(key=lambda r: r["date"])
                supplements.append(exchange)
        matched = next((r for r in rows if r["date"] == target), None)
        if (issues or not matched or (quote and abs(matched["close"]/quote["price"]-1) > .005)
                or any(r.get("unadjusted") for r in rows)
                or not {r["date"] for r in old if r["date"] <= target}.issubset({r["date"] for r in rows})):
            raise ValueError("重取後仍缺日線、價格衝突或歷史不完整，保留原序列")
        return rows, ref, supplements
    retry = client.attempt("歷史價格補取", aligned)
    if retry:
        from .refresh import replace_source
        data["prices"], source, supplements = retry
        data["intraday"] = source.get("intraday")
        replace_source(data, "history", source)
        data["sources"].extend(supplements)
    data["alignment"] = {"target": target, "status": "補取完成" if retry else "補取失敗",
                         "gaps": gaps, "exchange": [s["event_date"] for s in supplements] if retry else []}


def tw_history(asset, client, months=14, asof=None):
    """Official unadjusted monthly prices, used when the chart feed is unavailable."""
    today = asof or date.today()
    rows = []
    source = None
    for offset in range(months - 1, -1, -1):
        index = today.year * 12 + today.month - 1 - offset
        year, month = divmod(index, 12)
        url = ("https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?" +
               urllib.parse.urlencode({"date": "%04d%02d01" % (year, month + 1),
                                      "stockNo": asset["symbol"], "response": "json"}))
        if offset != months - 1:
            time.sleep(3)
        data = client.attempt("台股月線 " + str(year) + "-" + str(month + 1),
                              lambda: client.json(url), {})
        if data.get("stat") != "OK":
            continue
        for r in data.get("data", []):
            day = roc_date(r[0])
            close = number(r[6])
            if day and close and close > 0:
                rows.append({"date": day, "volume": number(r[1]), "open": number(r[3]),
                             "high": number(r[4]), "low": number(r[5]),
                             "close": close, "adjusted": close, "unadjusted": True})
        source = url
    if not rows:
        raise ValueError("交易所歷史價格不可用")
    return sorted(rows, key=lambda r: r["date"]), evidence(
        "交易所未還原日線", source, "臺灣證券交易所", rows[-1]["date"], rows[-1]["date"],
        True, "價格", summary="逐月查詢；未還原除權息及分割。")


def tw_latest(asset, client):
    url = TW_API + "exchangeReport/STOCK_DAY_ALL"
    row = next((r for r in client.json(url) if r.get("Code") == asset["symbol"]), None)
    if not row:
        raise ValueError("交易所未提供此代號的最新價格")
    return {"price": number(row.get("ClosingPrice")), "date": roc_date(row.get("Date")),
            "volume": number(row.get("TradeVolume"))}, evidence(
                "上市證券日成交資訊", url, "臺灣證券交易所", roc_date(row.get("Date")),
                roc_date(row.get("Date")), True, "價格")


def tw_fundamentals(asset, client):
    symbol = asset["symbol"]
    facts = []
    def add(metric, value, unit, period, url, title):
        value = number(value)
        if value is not None:
            facts.append({"metric": metric, "value": value, "unit": unit, "period": period,
                          "issued": roc_date(row.get("出表日期")),
                          "filed": roc_date(row.get("申報日期") or row.get("公告日期")),
                          "evidence": evidence(title, url, "臺灣證券交易所",
                              period if title == "每日估值" else roc_date(row.get("出表日期")), period, True)})
    url = TW_API + "exchangeReport/BWIBBU_ALL"
    rows = client.attempt("台股估值", lambda: client.json(url), [])
    row = next((r for r in rows if r.get("Code") == symbol), {})
    for key, metric, unit in (("PEratio", "pe", "倍"), ("PBratio", "pb", "倍"),
                              ("DividendYield", "dividend_yield", "%")):
        add(metric, row.get(key), unit, roc_date(row.get("Date")), url, "每日估值")
    if asset["type"] == "ETF":
        return facts
    url = TW_API + "opendata/t187ap05_L"
    rows = client.attempt("台股月營收", lambda: client.json(url), [])
    row = next((r for r in rows if r.get("公司代號") == symbol), {})
    month = str(row.get("資料年月", ""))
    period = str(int(month[:-2]) + 1911) + "-" + month[-2:] if month.isdigit() else None
    add("monthly_revenue", row.get("營業收入-當月營收"), "千元", period, url, "月營收")
    add("monthly_revenue_yoy", row.get("營業收入-去年同月增減(%)"), "%", period, url, "月營收")
    for sector in ("ci", "fh", "bd", "ins", "basi", "mim"):
        url = TW_API + "opendata/t187ap06_L_" + sector
        rows = client.attempt("台股損益表 " + sector, lambda: client.json(url), [])
        row = next((r for r in rows if r.get("公司代號") == symbol), None)
        if not row:
            continue
        period = str(int(row["年度"]) + 1911) + "-Q" + row["季別"]
        for key, metric, unit in (("營業收入", "revenue_ytd", "千元"),
                                  ("營業毛利（毛損）", "gross_profit_ytd", "千元"),
                                  ("營業利益（損失）", "operating_income_ytd", "千元"),
                                  ("淨利（損益）歸屬於母公司業主", "net_income_ytd", "千元"),
                                  ("基本每股盈餘（元）", "eps_ytd", "元/股")):
            add(metric, row.get(key), unit, period, url, "綜合損益表累計")
        revenue = number(row.get("營業收入"))
        for key, metric in (("營業毛利（毛損）", "gross_margin"),
                            ("營業利益（損失）", "operating_margin")):
            value = number(row.get(key))
            if revenue and value is not None:
                add(metric, 100 * value / revenue, "%", period, url, "累計損益表計算")
                facts[-1].update(numerator=value, denominator=revenue, formula="ratio_pct_v1")
        break
    for sector in ("ci", "fh", "bd", "ins", "basi", "mim"):
        url = TW_API + "opendata/t187ap07_L_" + sector
        rows = client.attempt("台股資產負債表 " + sector, lambda: client.json(url), [])
        row = next((r for r in rows if r.get("公司代號") == symbol), None)
        if not row:
            continue
        period = str(int(row["年度"]) + 1911) + "-Q" + row["季別"]
        for keys, metric in ((("資產總額", "資產總計"), "assets"),
                             (("負債總額", "負債總計"), "liabilities"),
                             (("權益總額", "權益總計"), "equity"),
                             (("歸屬於母公司業主之權益合計", "歸屬於母公司業主之權益"), "parent_equity")):
            value = next((row[k] for k in keys if row.get(k) not in ("", None)), None)
            add(metric, value, "千元", period, url, "資產負債表")
        break
    return facts


def tw_institutions(asset, client, day):
    if not day:
        return None
    url = ("https://www.twse.com.tw/rwd/zh/fund/T86?" + urllib.parse.urlencode(
        {"date": day.replace("-", ""), "selectType": "ALL", "response": "json"}))
    payload = client.json(url)
    fields = payload.get("fields", [])
    row = next((r for r in payload.get("data", []) if r[0] == asset["symbol"]), None)
    if not row:
        raise ValueError("無當日三大法人資料")
    values = {}
    for key in ("外陸資買賣超股數(不含外資自營商)", "投信買賣超股數", "自營商買賣超股數", "三大法人買賣超股數"):
        if key in fields:
            values[key] = number(row[fields.index(key)])
    return {"date": day, "net_shares": values, "evidence": evidence(
        "三大法人買賣超", url, "臺灣證券交易所", day, day, True)}


def tw_history_financials(asset, client):
    """Supplement official latest statements with labelled FinMind history."""
    start = "%04d-01-01" % (date.today().year - 6)
    datasets = (
        ("TaiwanStockFinancialStatements", {"Revenue": "revenue", "GrossProfit": "gross_profit",
            "OperatingIncome": "operating_income", "IncomeAfterTaxes": "net_income", "EPS": "eps",
            "PreTaxIncome": "pretax", "TAX": "tax", "InterestExpense": "interest"}),
        ("TaiwanStockBalanceSheet", {"TotalAssets": "assets", "Liabilities": "liabilities",
            "Equity": "equity", "EquityAttributableToOwnersOfParent": "parent_equity",
            "CurrentAssets": "current_assets", "CurrentLiabilities": "current_liabilities",
            "CashAndCashEquivalents": "cash", "Inventories": "inventory", "AccountsReceivableNet": "receivables"}),
        ("TaiwanStockCashFlowsStatement", {"CashFlowsFromOperatingActivities": "operating_cash_flow",
            "PropertyAndPlantAndEquipment": "capex"}))
    facts = []
    for dataset, mapping in datasets:
        url = "https://api.finmindtrade.com/api/v4/data?" + urllib.parse.urlencode(
            {"dataset": dataset, "data_id": asset["symbol"], "start_date": start})
        def fetch():
            payload = client.json(url, finmind=True)
            if payload.get("status") != 200:
                raise ValueError("FinMind 回應 " + str(payload.get("msg") or payload.get("status")))
            return payload.get("data", [])
        for row in client.attempt("台股歷史 " + dataset, fetch, []):
            metric, day, value = mapping.get(row.get("type")), row.get("date"), number(row.get("value"))
            if not metric or not day or value is None or row.get("stock_id") != asset["symbol"]:
                continue
            try:
                end = date.fromisoformat(day)
            except ValueError:
                continue
            if day[5:] not in ("03-31", "06-30", "09-30", "12-31"):
                continue
            fact = {"metric": metric, "value": value, "unit": "元/股" if metric == "eps" else "元",
                    "period": day, "evidence": evidence(row.get("origin_name") or metric, url,
                        "FinMind 財報彙整", None, day, False, "財報")}
            fact["evidence"]["confidence"] = "中（第三方彙整）"
            if row.get("filed") or row.get("published_at"):
                fact.update(filed=row.get("filed"), published_at=row.get("published_at"))
            if dataset == "TaiwanStockFinancialStatements":
                fact["start"] = date(end.year, end.month - 2, 1).isoformat()
            elif dataset == "TaiwanStockCashFlowsStatement":
                fact["start"] = date(end.year, 1, 1).isoformat()
                fact["period_basis"] = "年初至今累計"
            facts.append(fact)
    return facts


def tw_monthly(asset, client):
    """Use the reported revenue month, not the dataset's following-month date."""
    url = "https://api.finmindtrade.com/api/v4/data?" + urllib.parse.urlencode({
        "dataset": "TaiwanStockMonthRevenue", "data_id": asset["symbol"],
        "start_date": f"{date.today().year-6}-01-01"})
    payload = client.json(url, finmind=True)
    monthly = {}
    today = date.today().isoformat()
    for r in payload.get("data") or []:
        if r.get("stock_id") != asset["symbol"] or r.get("country") not in ("Taiwan", None):
            continue
        try:
            period = date(int(r["revenue_year"]), int(r["revenue_month"]), 1).isoformat()[:7]
            filed = date.fromisoformat(r["create_time"]).isoformat() if r.get("create_time") else None
        except (ValueError, KeyError, TypeError, OverflowError):
            continue
        value = number(r.get("revenue"))
        if value is not None and period < today[:7] and (not filed or filed <= today):
            monthly[period] = dict(period=period, value=value/1000, filed=filed)
    if not monthly:
        raise ValueError("缺少歷史月營收")
    return list(monthly.values()), evidence("歷史月營收", url, "FinMind", kind="月營收")


def tw_multiples(asset, client):
    url = "https://api.finmindtrade.com/api/v4/data?" + urllib.parse.urlencode({
        "dataset": "TaiwanStockPER", "data_id": asset["symbol"], "start_date": f"{date.today().year-5}-01-01"})
    payload = client.json(url, finmind=True)
    months = {}
    for row in payload.get("data") or []:
        if row.get("stock_id") != asset["symbol"]:
            continue
        stamp = date.fromisoformat(row["date"]).isoformat()
        if stamp <= date.today().isoformat() and stamp > months.get(stamp[:7], {}).get("date", ""):
            months[stamp[:7]] = dict(date=stamp, pe=number(row.get("PER")), pb=number(row.get("PBR")),
                                     dividend_yield=number(row.get("dividend_yield")))
    if not months:
        raise ValueError("FinMind 未提供歷史估值")
    latest = max(r["date"] for r in months.values())
    return list(months.values()), evidence("月末本益比與股價淨值比", url, "FinMind", latest, latest, kind="歷史估值")


SEC_TAGS = {
    "cash": ("CashAndCashEquivalentsAtCarryingValue",), "inventory": ("InventoryNet",),
    "receivables": ("AccountsReceivableNetCurrent",), "current_assets": ("AssetsCurrent",),
    "current_liabilities": ("LiabilitiesCurrent",), "long_debt": ("LongTermDebtNoncurrent",),
    "short_debt": ("DebtCurrent",), "tax": ("IncomeTaxExpenseBenefit",),
    "pretax": ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",),
    "interest": ("InterestExpenseNonOperating", "InterestExpense"),
    "dividends": ("PaymentsOfDividendsCommonStock", "PaymentsOfDividends"),
    "buybacks": ("PaymentsForRepurchaseOfCommonStock",), "da": ("DepreciationDepletionAndAmortization",),
    "revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"),
    "net_income": ("NetIncomeLoss",), "gross_profit": ("GrossProfit",),
    "operating_income": ("OperatingIncomeLoss",),
    "eps": ("EarningsPerShareDiluted", "EarningsPerShareBasic"),
    "operating_cash_flow": ("NetCashProvidedByUsedInOperatingActivities",),
    "capex": ("PaymentsToAcquirePropertyPlantAndEquipment",),
    "assets": ("Assets",), "liabilities": ("Liabilities",),
    "equity": ("StockholdersEquity",),
    "shares": ("CommonStockSharesOutstanding",),
}


def sec_fundamentals(asset, client):
    cik = asset.get("cik")
    if not cik:
        raise ValueError("缺少 SEC CIK")
    url = "https://data.sec.gov/api/xbrl/companyfacts/CIK%010d.json" % int(cik)
    data = client.json(url, sec=True).get("facts", {}).get("us-gaap", {})
    facts = []
    for metric, tags in SEC_TAGS.items():
        for tag in tags:
            units = data.get(tag, {}).get("units", {})
            unit = "USD/shares" if metric == "eps" else "shares" if metric == "shares" else "USD"
            values = units.get(unit, [])
            # Keep annual and discrete quarterly periods separately; exclude YTD flows.
            selected = {}
            for row in values:
                if (row.get("form") or "").removesuffix("/A") not in ("10-K", "10-Q", "20-F", "40-F") or not row.get("end"):
                    continue
                start, end = row.get("start"), row["end"]
                if start:
                    days = (date.fromisoformat(end) - date.fromisoformat(start)).days
                    if not (75 <= days <= 105 or 350 <= days <= 380 or
                            metric in ("operating_cash_flow", "capex") and 150 <= days <= 290):
                        continue
                elif metric not in ("assets", "liabilities", "equity", "shares", "current_assets",
                                     "current_liabilities", "cash", "inventory", "receivables", "short_debt", "long_debt"):
                    continue
                selected.setdefault((start or "", end), []).append(row)
            periods = sorted(selected, key=lambda p: p[1])[-40:]
            for start, end, row in ((a, b, item) for a, b in periods for item in selected[a, b]):
                accession = row.get("accn", "").replace("-", "")
                filing = ("https://www.sec.gov/Archives/edgar/data/%d/%s/" % (int(cik), accession)
                          if accession else url)
                facts.append({"metric": metric, "value": number(row.get("val")), "unit": unit,
                              "period": end, "start": start, "filed": row.get("filed"),
                              "fiscal_year": row.get("fy"), "fiscal_period": row.get("fp"),
                              "version_id": row.get("accn"),
                              "evidence": evidence(tag, filing, "SEC EDGAR", row.get("filed"),
                                                   end, True, "財報")})
            if selected:
                break
    return facts


def macro_data(client):
    result = {}
    base = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="

    def series(ids):
        url = base + ids
        raw = client.get(url, limit=5 * 1024 * 1024).decode("utf-8-sig")
        rows = csv.reader(io.StringIO(raw))
        fields = next(rows, [])
        if fields[1:] != ids.split(","):
            raise ValueError("FRED 欄位不符")
        points = {k: [] for k in fields[1:]}
        for row in rows:
            if not row or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row[0]):
                continue
            for key, item in zip(fields[1:], row[1:]):
                value = number(item)
                if value is not None and (key != "DEXTAUS" or value > 0):
                    points[key].append((row[0], value))
        return points, url

    try:
        rates, url = series("DGS10,DEXTAUS")
    except (OSError, ValueError, csv.Error):
        rates, url = client.attempt("美國總體經濟資料（利率）", lambda: series("DGS10"), ({}, ""))
    cpi, cpi_url = client.attempt("美國總體經濟資料（CPI）", lambda: series("CPIAUCSL"), ({}, ""))
    for key, name, unit in (("DGS10", "美國 10 年期公債殖利率", "%"),
                            ("DEXTAUS", "美元兌新台幣", "新台幣／美元"), ("CPIAUCSL", "美國 CPI", "指數")):
        values = cpi.get(key) if key == "CPIAUCSL" else rates.get(key)
        if not values:
            client.errors.append("美國總體經濟資料：未取得"+name)
        else:
            day, value = values[-1]
            result[name] = {"value": value, "date": day, "unit": unit,
                            "history": values[-(60 if key == "CPIAUCSL" else 1260):],
                            "evidence": evidence(name, cpi_url if key == "CPIAUCSL" else url,
                                                 "FRED", day, day, True, "總體經濟")}
            if key == "CPIAUCSL" and len(values) >= 13 and values[-13][1]:
                result[name]["yoy"] = (value / values[-13][1] - 1) * 100
    return result


def sec_filings(asset, client):
    cik = asset.get("cik")
    if not cik:
        return []
    url = "https://data.sec.gov/submissions/CIK%010d.json" % int(cik)
    payload = client.json(url, sec=True)
    if str(payload.get("sic", ""))[:2] in {"60", "61", "62", "63", "64"}:
        asset["sector"] = "金融"
    recent = payload["filings"]["recent"]
    result = []
    accepted = dict(zip(recent["accessionNumber"], recent.get("acceptanceDateTime", [])))
    for form, filed, accession, document in zip(recent["form"], recent["filingDate"],
                                                recent["accessionNumber"], recent["primaryDocument"]):
        if form not in ("10-K", "10-Q", "8-K", "20-F", "6-K", "N-PORT"):
            continue
        link = "https://www.sec.gov/Archives/edgar/data/%d/%s/%s" % (
            int(cik), accession.replace("-", ""), urllib.parse.quote(document))
        result.append(evidence(form + " 公告", link, "SEC EDGAR", filed, None, True,
                               "官方重大公告", summary="申報文件，內容須查閱原文。", impact=2,
                               published_at=accepted.get(accession),
                               sentiment="neutral", horizon="待評估", priced_in="未知"))
    return result[:20]


def news_kind(title):
    rules = [
        ("尚未證實的市場傳聞", r"rumou?r|reportedly|傳聞|謠言|據傳"),
        ("法人及分析師觀點", r"analyst|upgrade|downgrade|法人|分析師|券商|目標價"),
        ("政策與總體經濟", r"tariff|fed\b|rates?\b|關稅|央行|利率|政策|通膨"),
        ("財務及營運消息", r"earnings|revenue|profit|財報|營收|獲利|季報|業績"),
        ("產業趨勢", r"industry|demand|supply|產業|供應|需求|庫存"),
    ]
    return next((kind for kind, pattern in rules if re.search(pattern, title, re.I)), "一般新聞")


def news_rss(asset, client):
    from ..news_data import parse_feed, clean_text
    query = asset["name"] + " " + asset["symbol"] + " when:90d"
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": query, "hl": "zh-TW" if asset["market"] == "TW" else "en-US",
         "gl": "TW" if asset["market"] == "TW" else "US",
         "ceid": "TW:zh-Hant" if asset["market"] == "TW" else "US:en"})
    payload = client.get(url, limit=5 * 1024 * 1024)
    obtained = utcnow()
    items = parse_feed(payload, "Google News 索引", obtained, item_sources=True)
    result = []
    for item in items[:100]:
        title, link = clean_text(item["title"]), item["url"]
        published = item["published_at"][:10] or None
        source = clean_text(item["source"])
        if item["published_at"] and datetime.fromisoformat(item["published_at"]) > datetime.fromisoformat(obtained):
            continue
        if title and link.startswith("https://"):
            result.append(evidence(title, link, source, published, None, False, news_kind(title),
                                   summary=title, horizon="待評估", priced_in="未知",
                                   published_at=item["published_at"], available_at=obtained))
    return result


def reddit(asset, client):
    query = urllib.parse.urlencode({"q": asset["symbol"], "sort": "new", "t": "year", "limit": 100})
    data = client.json("https://www.reddit.com/search.json?" + query)
    rows = []
    for child in data.get("data", {}).get("children", []):
        row = child["data"]
        stamp = row.get("created_utc")
        published = datetime.fromtimestamp(stamp, timezone.utc).date().isoformat() if stamp else None
        rows.append(evidence(row["title"], "https://www.reddit.com" + row["permalink"],
                             "Reddit", published, None, False, "投資社群討論",
                             published_at=datetime.fromtimestamp(stamp, timezone.utc).isoformat() if stamp else "",
                             summary=row["title"], horizon="待評估", priced_in="未知"))
    return rows


def collect(asset, client):
    data = {"prices": [], "facts": [], "events": [], "sources": [], "fund": {}}
    price = client.attempt("歷史價格", lambda: yahoo_prices(asset, client))
    if price:
        data["prices"], source = price
        data["intraday"] = source.get("intraday")
        data["sources"].append(source)
    elif asset["market"] == "TW" and asset["type"] != "指數":
        price = client.attempt("交易所歷史價格", lambda: tw_history(asset, client))
        if price:
            data["prices"], source = price
            data["sources"].append(source)
    if asset["type"] == "指數":
        pass  # No stock quotes, company filings or ETF holdings for indices.
    elif asset["market"] == "TW":
        latest = client.attempt("交易所最新價格", lambda: tw_latest(asset, client))
        if latest:
            data["quote"], source = latest
            data["sources"].append(source)
            reconcile_history(asset, data, client)
            data["institutions"] = client.attempt("三大法人", lambda: tw_institutions(
                asset, client, data["quote"]["date"]))
        from . import capital
        end = (data.get("quote") or {}).get("date") or (data["prices"][-1]["date"] if data["prices"] else None)
        capital.collect(client, asset, data, end)
        data["facts"] = client.attempt("台股財務", lambda: tw_fundamentals(asset, client), [])
        if asset["type"] == "股票":
            data["facts"] += client.attempt("台股歷史財務", lambda: tw_history_financials(asset, client), [])
            monthly = client.attempt("歷史月營收", lambda: tw_monthly(asset, client))
            if monthly:
                data["monthly"], ref = monthly
                data["sources"].append(ref)
            history = client.attempt("歷史估值", lambda: tw_multiples(asset, client))
            if history:
                data["multiples"], ref = history
                data["sources"].append(ref)
        fund = asset.get("fund")
        if fund:
            data["fund"] = {"index": fund.get("標的指數/追蹤指數名稱"),
                            "type": fund.get("基金類型"), "units": number(fund.get("發行單位數/轉換數")),
                            "evidence": evidence("基金基本資料", TW_API + "opendata/t187ap47_L",
                                                 "臺灣證券交易所", roc_date(fund.get("出表日期")),
                                                 official=True)}
    elif asset["type"] != "ETF":
        data["facts"] = client.attempt("SEC 財報", lambda: sec_fundamentals(asset, client), [])
        data["events"] += client.attempt("SEC 公告", lambda: sec_filings(asset, client), [])
    if not data.get("quote") and data.get("prices"):
        reconcile_history(asset, data, client)
    data["events"] += client.attempt("新聞搜尋", lambda: news_rss(asset, client), [])
    data["events"] += client.attempt("Reddit 公開討論", lambda: reddit(asset, client), [])
    target = benchmark(asset)
    bench = (client.attempt("大盤比較", lambda: yahoo_prices(target, client))
             if asset["symbol"] != target["symbol"] else None)
    if bench:
        data["benchmark"], source = bench
        source["series"] = "benchmark"
        data["sources"].append(source)
    from . import feeds
    feeds.collect(asset, data, client)
    data["macro"] = client.attempt("美國總體經濟資料", lambda: macro_data(client), {})
    if asset["type"] == "ETF":
        from .funds import collect_fund
        collect_fund(asset, client, data)
    return data
