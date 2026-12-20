"""Known fund identities. Never select an adapter solely from a name substring."""
from urllib.parse import urlsplit
import re

# Market, ticker -> issuer, identity labels, issuer domain, holdings adapter.
REGISTRY = {
    "TW-0050": ("元大投信", ("元大", "Yuanta"), "yuantaetfs.com", "yuanta"),
    "TW-0056": ("元大投信", ("元大", "Yuanta"), "yuantaetfs.com", "yuanta"),
    "TW-006208": ("富邦投信", ("富邦", "Fubon"), "fubon.com", None),
    "TW-00878": ("國泰投信", ("國泰", "Cathay"), "cathaysite.com.tw", None),
    "US-SPY": ("State Street", ("State Street", "SPDR"), "ssga.com", "spdr"),
    "US-IVV": ("iShares", ("iShares", "BlackRock"), "ishares.com", "ishares"),
    "US-VOO": ("Vanguard", ("Vanguard",), "vanguard.com", None),
    "US-QQQ": ("Invesco", ("Invesco",), "invesco.com", None),
}


# Product identities only. Never substitute the corresponding price index for total returns.
BENCHMARKS = {
    "SPY": ("S&P 500 Index", "https://www.ssga.com/us/en/individual/etfs/state-street-spdr-sp-500-etf-trust-spy"),
    "VOO": ("S&P 500 Index", "https://investor.vanguard.com/investment-products/etfs/profile/voo"),
    "QQQ": ("Nasdaq-100 Index", "https://www.invesco.com/us/en/financial-products/etfs/invesco-qqq-trust-series-1.html"),
}


def identify(asset):
    symbol = asset["symbol"]
    key = asset["market"]+"-"+symbol
    raw = asset.get("fund") or {}
    name = asset.get("name") or ""
    if asset.get("type") != "ETF" or raw.get("基金代號", symbol) != symbol:
        return None
    record = REGISTRY.get(key)
    if not record:
        return None
    names = [name, raw.get("基金簡稱"), raw.get("基金中文名稱"), asset.get("issuer")]
    for label in filter(None, names):
        if label != symbol and not any(x.lower() in label.lower() for x in record[1]):
            return None
    if not any(t and t != symbol for t in names) and key not in ("TW-0050", "TW-0056", "US-SPY"):
        return None
    return dict(issuer=record[0], domain=record[2], adapter=record[3])


def supplemental(asset, inputs):
    """Accept dated, explicitly attributed weights. A user copy is never official confirmation."""
    record = identify(asset)
    url = inputs["url"]
    host = (urlsplit(url).hostname or "").lower()
    if (not record or record["adapter"] or inputs.get("issuer") != record["issuer"]
            or not (host == record["domain"] or host.endswith("."+record["domain"]))):
        raise ValueError("補充持股需核對基金代號、發行商及官方網站，不能覆寫自動來源")
    items = inputs["holdings"]
    if not isinstance(items, list) or not 1 <= len(items) <= 3000:
        raise ValueError("持股清單長度不符")
    seen, rows = set(), []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("持股格式錯誤")
        symbol, weight = item.get("symbol"), item.get("weight")
        if (not isinstance(symbol, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}", symbol)
                or symbol in seen or type(weight) not in (int, float) or not 0 < weight <= 100):
            raise ValueError("持股代號重複或權重無效")
        seen.add(symbol)
        rows.append(dict(symbol=symbol, weight=weight, name=symbol))
    if sum(r["weight"] for r in rows) > 101:
        raise ValueError("持股合計超出可用範圍")
    return rows, dict(inputs["evidence"], title="使用者補充持股", kind="基金持股",
                      source=record["issuer"]+" · 本機補充待核實", supplemental=True)
