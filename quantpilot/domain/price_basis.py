"""Market prices are per share. Execution and total-return series are separate."""

from .metrics import positive

VERSION = "price-2"


def evidence(data):
    return next((s for s in data.get("sources", []) if s.get("kind") == "價格"
                 and "日線" in s.get("title", "") and s.get("series") != "benchmark"
                 and (s.get("series") == "history" or "%5E" not in s.get("url", "").upper())), {})


def factor(row):
    if not row.get("unadjusted") and positive(row.get("close")) and positive(row.get("adjusted")):
        return row["adjusted"] / row["close"]
    return None


def check_execution(bars):
    for bar in bars:
        if (bar.get("adjusted_only") or bar.get("basis", "raw") != "raw"
                or bar.get("price_basis", "raw") != "raw"):
            raise ValueError("成交與股息入帳只接受未還原交易價，禁止重複計入股息")


def describe(bars):
    factors = [[r["date"], factor(r)] for r in bars]
    # A supplied adjusted series may include distributions. Never add ledger cash to it.
    change = None
    if len(bars) >= 2 and all(v is not None for _, v in factors):
        change = 100*(bars[-1]["adjusted"]/bars[0]["adjusted"] - 1)
    return dict(version=VERSION, execution="raw", research="adjusted",
                providerAdjustedReturnPct=change, extraDividendsOnAdjusted=False,
                adjustment="adjusted/close", dividend="post-split per share",
                factors=factors)
