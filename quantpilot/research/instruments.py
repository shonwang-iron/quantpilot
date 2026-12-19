"""Supported benchmark aliases and storage identifiers independent of provider symbols."""

BENCHMARKS = {
    "TWII": ("TW", "臺灣加權指數", ("TAIEX", "加權指數", "台灣加權指數", "台股加權指數")),
    "GSPC": ("US", "標普 500 指數", ("SPX", "S&P500", "標普500", "標準普爾500")),
    "SOX": ("US", "費城半導體指數", ("費半", "費城半導體")),
    "IXIC": ("US", "那斯達克綜合指數", ("NASDAQ COMPOSITE", "納斯達克綜合指數")),
    "DJI": ("US", "道瓊工業指數", ("DJIA", "道瓊工業平均指數", "道瓊指數")),
}


def resolve_index(value):
    def normal(s):
        return "".join(s.upper().split())
    token = normal(value)
    for code, (market, label, aliases) in BENCHMARKS.items():
        if token in {normal(x) for x in (code, "^"+code, "IDX."+code, label, *aliases)}:
            return dict(symbol="IDX."+code, name=label, ticker="^"+code, market=market,
                        currency="點", type="指數", fund=None)
    return None


def benchmark(asset):
    return resolve_index("^TWII" if asset["market"] == "TW" else "^GSPC")
