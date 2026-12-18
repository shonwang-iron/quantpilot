"""Stable section names with read-only compatibility for numbered research reports."""

REPORT_VERSION = 2
SECTIONS = ("summary", "market", "rating", "news", "sentiment", "fundamentals",
            "industry", "supply_chain", "peers", "technical", "scenarios",
            "upside", "risks", "calendar", "outlook", "thesis", "changes", "sources")


def section(report, key):
    sections = report["sections"]
    if isinstance(key, int):
        key = SECTIONS[key - 1]
    if any(s.get("id") for s in sections):
        for s in sections:
            if s.get("id") == key:
                return s
        raise ValueError("研究報告缺少章節 " + key)
    return sections[SECTIONS.index(key)]


def score_version(asset):
    return {"股票": "stock-8-v1", "ETF": "etf-v1", "指數": "index-unrated"}.get(asset["type"], "unknown")


def index_model():
    return {"profile": "指數", "metrics": [], "multiples": {}}


def unrated():
    return dict(total=None, label="指數不套用公司評分", coverage=0, weighted_points=0,
                items={}, weights={}, labels={})
