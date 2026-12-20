"""Stable section names with read-only compatibility for numbered research reports."""

REPORT_VERSION = 4
# The AI input contract and the original v1/v2 files use these 18 topic numbers.
LEGACY = ("summary", "market", "rating", "news", "sentiment", "fundamentals",
            "industry", "supply_chain", "peers", "technical", "scenarios",
            "upside", "risks", "calendar", "outlook", "thesis", "changes", "sources")


TITLES = {
    "summary": "研究摘要", "market": "市場總覽", "price": "股價走勢", "technical": "技術分析",
    "flow": "籌碼與資金", "fundamentals": "基本面", "valuation": "估值分析", "industry": "產業分析",
    "sentiment": "市場情緒", "scenarios": "未來情境預測", "risks": "投資風險", "rating": "綜合評分",
    "calendar": "重要催化事件", "thesis": "投資論點", "monitor": "後續觀察指標", "sources": "資料來源",
}
SECTIONS = tuple(TITLES)
MERGED = dict(news="sentiment", supply_chain="industry", peers="industry", upside="calendar",
              outlook="monitor", changes="monitor")


def modern(report):
    return report.get("version", 1) >= 3 or len(report["sections"]) == len(SECTIONS)


def section(report, key):
    sections = report["sections"]
    if isinstance(key, int):
        key = LEGACY[key - 1]
    order = SECTIONS if modern(report) else LEGACY
    if order is SECTIONS:
        key = MERGED.get(key, key)
    if any(s.get("id") for s in sections):
        for s in sections:
            if s.get("id") == key:
                return s
        raise ValueError("研究報告缺少章節 " + key)
    return sections[order.index(key)]


def topic(report, number):
    """Recover original prompt boundaries, without copying unrelated merged blocks."""
    if not modern(report):
        return section(report, number)
    key = LEGACY[number-1]
    sections = [section(report, key)]
    for part in {"market": ("price", "flow"), "fundamentals": ("flow",),
                 "technical": ("risks",), "scenarios": ("valuation",)}.get(key, ()):
        sections.append(section(report, part))
    return dict(blocks=[b for sec in sections for b in sec["blocks"] if b.get("topic", key) == key])


def score_version(asset, horizon=12):
    model = {"股票": "stock", "ETF": "etf"}.get(asset["type"])
    if not model:
        return "index-unrated" if asset["type"] == "指數" else "unknown"
    return f"{model}-{asset['market'].lower()}-v{4 if model == 'stock' else 3}-{horizon}m"


def index_model():
    return {"profile": "指數", "metrics": [], "multiples": {}}


def unrated():
    return dict(total=None, label="指數不套用公司評分", coverage=0, weighted_points=0,
                items={}, weights={}, labels={})
