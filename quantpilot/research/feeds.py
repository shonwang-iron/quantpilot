"""Descriptive industry and consensus data. Never backfill forecasts or quarterly scores."""
import csv
from datetime import date
import io
import os
from urllib.parse import urlencode

from .providers import number, roc_date, TW_API
from .quality import day, positive

PRODUCTION = {
    "NVDA": ("IPG3344S", "美國半導體與電子零組件生產"),
    "AMD": ("IPG3344S", "美國半導體與電子零組件生產"),
    "INTC": ("IPG3344S", "美國半導體與電子零組件生產"),
    "AAPL": ("IPG334S", "美國電腦與電子產品生產"),
}


def observation(metric, name, value, unit, period, source, url, note, published=None):
    return dict(metric=metric, name=name, value=value, unit=unit, period=period, source=source,
                url=url, note=note, date=published or date.today().isoformat(),
                status="公開資料" if published else "取得日，原始發布日不明", automated=True)


def sector_data(asset, client):
    if asset["market"] == "US":
        code, label = PRODUCTION[asset["symbol"]]
        url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="+code
        raw = client.get(url, limit=5_000_000).decode("utf-8-sig")
        rows = [observation("供給", label, number(r[1]), "指數", r[0], "FRED", url,
                            "美國產出代理指標，可能含修訂，不能代替個股或產業營收")
                for r in csv.reader(io.StringIO(raw)) if len(r) >= 2 and day(r[0])
                and r[0] <= date.today().isoformat() and number(r[1]) is not None]
        if not rows:
            raise ValueError("無有效產出序列")
        return rows[-60:]
    url = TW_API+"opendata/t187ap05_L"
    rows = client.json(url)
    current = next((r for r in rows if r.get("公司代號") == asset["symbol"]), {})
    month, sector = current.get("資料年月", ""), current.get("產業別")
    stamp = roc_date(current.get("出表日期"))
    period = roc_date(month+"01")
    if not sector or not stamp or not period or not period <= stamp <= date.today().isoformat():
        raise ValueError("缺少月營收資料期、出表日或產業別")
    matched = []
    for r in rows:
        if (r.get("產業別"), r.get("資料年月"), roc_date(r.get("出表日期"))) != (sector, month, stamp):
            continue
        a, b = number(r.get("營業收入-當月營收")), number(r.get("營業收入-去年當月營收"))
        if a is not None and a >= 0 and positive(b):
            matched.append((a, b))
    if len(matched) < 2:
        raise ValueError("同產業可配對樣本不足")
    value = 100*(sum(a for a,b in matched)/sum(b for a,b in matched)-1)
    return [observation("產業成長", sector+"上市公司月營收年增", value, "%", period, "臺灣證券交易所", url,
                        f"同月可配對 {len(matched)} 家營收合計年增，月初代表資料月份，未涵蓋未申報公司", stamp)]


def consensus(asset, client, metric):
    code = asset["symbol"]
    ratings = metric == "評級"
    path = "recommendation" if ratings else "price-target"
    url = "https://finnhub.io/api/v1/stock/"+path+"?"+urlencode({"symbol": code})
    raw = client.json(url, finnhub=True)
    today = date.today().isoformat()
    if not ratings:
        stamp = day(str(raw.get("lastUpdated", ""))[:10]) if isinstance(raw, dict) else None
        value = number(raw.get("targetMean")) if stamp else None
        if not stamp or stamp > today or raw.get("symbol") != code or not positive(value):
            raise ValueError("無有效目標價、日期或權限不足")
        return [observation(metric, "Finnhub 平均目標價", value, "USD", stamp, "Finnhub", url,
                            "來源更新日，預測期限未提供，不代入正式情境", stamp)]
    rows = []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict) or r.get("symbol") != code or not day(r.get("period")) or r["period"] > today:
            continue
        counts = [r.get(k) for k in ("strongSell", "sell", "hold", "buy", "strongBuy")]
        if not all(type(v) is int and v >= 0 for v in counts) or not sum(counts):
            continue
        score = sum(i*n for i,n in enumerate(counts, 1))/sum(counts)
        rows.append(observation(metric, "Finnhub 分析師評級", score, "分", r["period"], "Finnhub", url,
                                f"{sum(counts)} 份評級，強賣至強買按 1～5 分等距加權，越高越正向"))
    if not rows:
        raise ValueError("無有效評級或權限不足")
    return rows


def collect(asset, data, client):
    if asset["type"] != "股票":
        return
    rows = []
    if asset["market"] == "TW" or asset["symbol"] in PRODUCTION:
        rows.extend(client.attempt("產業公開序列", lambda: sector_data(asset, client), []))
    if asset["market"] == "US" and os.getenv("FINNHUB_API_KEY"):
        for metric in ("評級", "市場預期"):
            rows.extend(client.attempt("Finnhub "+metric, lambda: consensus(asset, client, metric), []))
    data["public_series"] = rows


def merge(previous, latest):
    """Last version per provider/series/period. Never merge user observations into this store."""
    groups = {}
    for r in [*previous, *latest]:
        key = (r["metric"], r["name"], r["source"], r["unit"])
        groups.setdefault(key, {})[r["period"]] = r
    return [group[k] for group in groups.values() for k in sorted(group)[-60:]]
