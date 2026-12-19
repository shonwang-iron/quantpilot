"""Conservative title classification and traceable, bounded event clustering."""

import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, timedelta
from statistics import mean
from urllib.parse import urlsplit

from .quality import day
from .sessions import event_time
from .sampling import reliability

CHANNELS = ("官方與營運", "財經新聞", "法人觀點", "社群討論")
POS = re.compile(r"獲利成長|營收成長|創新高|上漲|利多|突破|強勁|增長|年增|上修|優於預期|"
                 r"\b(?:growth|surges?|surged|beats?|upgrades?|upgraded|record profit|raises guidance)\b")
NEG = re.compile(r"虧損|營收衰退|下跌|利空|裁員|衰退|暴跌|違約|年減|下修|跌破|低於預期|"
                 r"\b(?:loss(?:es)?|declines?|downgrades?|downgraded|miss(?:es|ed)?|layoffs?|crisis)\b")
NEUTRAL = re.compile(r"公告|公布|法說會|股東會|報告|\b(?:meeting|filing|report)\b")
UNCLEAR = re.compile(r"否認|否決|並未|未見|沒有|不會|不再|傳聞|闢謠|未能|未達|未成長|[?？]|"
                     r"\b(?:not|no|never|den(?:y|ies|ied)|rumou?rs?|reportedly|avoids?)\b")
SLOW = re.compile(r"(?:成長|增長|增速|增幅).{0,4}(?:趨緩|放緩|減速|收斂)|\bgrowth (?:slows?|slowed|decelerates?)\b")
FAST = re.compile(r"(?:成長|增長|增速).{0,4}加速|\bgrowth accelerates?\b")
SPAM = re.compile(r"賭博|代操保證|保證獲利|加\s*line|guaranteed profit|crypto giveaway", re.I)
REPUTABLE = ("reuters", "bloomberg", "中央社", "經濟日報", "工商時報", "聯合新聞網", "udn", "yahoo股市")


def sentiment_score(title):
    text = unicodedata.normalize("NFKC", title).casefold()
    if UNCLEAR.search(text):
        return None
    if SLOW.search(text):
        return -1
    if FAST.search(text):
        return 1
    pos, neg = bool(POS.search(text)), bool(NEG.search(text))
    if pos and neg:
        return None
    return 1 if pos else -1 if neg else 0 if NEUTRAL.search(text) else None


def source_tier(row):
    kind = row.get("kind")
    if kind == "尚未證實的市場傳聞":
        return "D"
    if kind == "投資社群討論":
        return "C"
    try:
        host = (urlsplit(row.get("url") or "").hostname or "").lower()
    except ValueError:
        return "待核實"
    if host in ("fred.stlouisfed.org", "www.bls.gov", "www.bea.gov", "www.federalreserve.gov"):
        return "A"
    if row.get("official"):
        return "A" if host.endswith((".gov.tw", ".gov")) and host not in (
            "sec.gov", "www.sec.gov", "data.sec.gov") else "S"
    if kind == "法人及分析師觀點" or (row.get("source") or "").casefold() in REPUTABLE:
        return "B"
    return "待核實"


def channel(row):
    kind = row.get("kind")
    if kind == "投資社群討論":
        return CHANNELS[3]
    if kind == "法人及分析師觀點":
        return CHANNELS[2]
    if row.get("official") or kind == "財務及營運消息":
        return CHANNELS[0]
    return CHANNELS[1]


def title_key(row):
    text = unicodedata.normalize("NFKC", row["title"]).casefold()
    source = (row.get("source") or "").casefold()
    if source and text.endswith(" - " + source):
        text = text[:-len(source)-3]
    text = re.sub(r"[^\w.%+\-]|_", "", text)
    for pattern, word in ((r"營業收入", "營收"), (r"年增率達|年增率|較去年同期成長", "年增"),
                          (r"每股稅後盈餘|每股盈餘", "eps"), (r"再創歷史新高|創歷史新高", "創新高")):
        text = re.sub(pattern, word, text)
    return text


def related(title, asset):
    if not asset:
        return True
    from .providers import ALIASES
    ticker = asset["symbol"]
    names = [asset["name"], ticker] + [a for a, s in ALIASES.items() if s == ticker]
    return any(re.search(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])", title, re.I)
               for name in names if name)


def same_event(a, b):
    if a.get("url") and a["url"] == b.get("url"):
        return True
    # Recurring filings often have identical titles but different accessions.
    if a.get("official") and b.get("official") and a.get("url") != b.get("url"):
        return False
    if a.get("event_date") and b.get("event_date") and a["event_date"] != b["event_date"]:
        return False
    x, y = a["_key"], b["_key"]
    da, db = a.get("published"), b.get("published")
    if not da or not db or abs((date.fromisoformat(da)-date.fromisoformat(db)).days) > 2:
        return False
    if (a["tier"] in ("C", "D") or b["tier"] in ("C", "D")) and a["tier"] != b["tier"]:
        return False
    if x == y:
        return True
    if min(len(x), len(y)) < 10 or a["score"] != b["score"]:
        return False
    if re.findall(r"[+-]?\d+(?:\.\d+)?%?", x) != re.findall(r"[+-]?\d+(?:\.\d+)?%?", y):
        return False
    # Character bigrams tolerate small edits in Chinese without a tokenizer.
    left, right = set(zip(x, x[1:])), set(zip(y, y[1:]))
    return len(left & right) / len(left | right) >= .78


def prepare_events(raw, ai_events=(), asset=None):
    from ..news_data import clean_text
    groups = []
    for origin, items in (("AI", ai_events), ("公開資料", raw)):
        for original in items:
            row = dict(original)
            row["origin"] = origin
            title = clean_text(row.get("title"))
            row["title"] = title
            if not title or SPAM.search(title):
                continue
            row["_key"] = title_key(row)
            if not row["_key"]:
                continue
            if asset and asset.get("market") in ("TW", "US"):
                if len(row.get("published") or "") > 10:
                    row.setdefault("published_at", row["published"])
                row.update(event_time(row, asset["market"]))
            row["published"] = day((row.get("published") or "")[:10])
            kind = row.get("kind")
            row["tier"] = source_tier(row)
            row["channel"] = channel(row)
            row["relevant"] = origin == "AI" or bool(row.get("official")) or related(title, asset)
            label = row.get("sentiment")
            score = { "正向": 1, "中性": 0, "負向": -1 }.get(label)
            method = "來源分類" if origin != "AI" else "AI 分類"
            if not row["relevant"]:
                score, method = None, "標的關聯待核對"
            elif row["tier"] == "D":
                score, method = None, "傳聞不計分"
            elif score is None:
                clean_title = title.removesuffix(" - " + (row.get("source") or ""))
                score = None if row.get("official") else sentiment_score(clean_title)
                method = "標題規則" if score is not None else "語意待核對"
            row.update(score=score, method=method,
                       sentiment={1:"正向", 0:"中性", -1:"負向"}.get(score, "未評估"))
            if not row.get("impact"):
                row["impact"] = {"官方重大公告": 3, "財務及營運消息": 3, "政策與總體經濟": 3,
                                 "產業趨勢": 2, "法人及分析師觀點": 2}.get(kind, 1)
                row["impact_method"] = "類型初估"
            if row.get("level") not in ("L1", "L2", "L3"):
                row["level"] = "L2" if row["impact"] >= 3 else "L1"
            row.setdefault("horizon", "待評估")
            row.setdefault("priced_in", "未知")
            match = next((g for g in groups if same_event(row, g[0])), None)
            if match is None:
                groups.append([row])
            else:
                match.append(row)
    events = []
    for group in groups:
        lead = max(group, key=lambda r: (bool(r.get("official")), r["relevant"],
                   r["method"] == "AI 分類", r["score"] is not None, r["tier"] == "B"))
        evidence = {}
        for r in group:
            evidence.setdefault(r.get("url") or (r["_key"], r.get("source")),
                                {k: r.get(k) for k in ("url", "title", "source", "published", "tier",
                                                       "event_date", "official", "origin")})
        lead["reports"] = list(evidence.values())
        lead["level"] = max(r["level"] for r in group)
        lead["impact"] = max(r["impact"] for r in group)
        lead.pop("_key")
        events.append(lead)
    return sorted(events, key=lambda r: r.get("published") or "", reverse=True)


def index(rows):
    return 100 * mean(r["score"] for r in rows) if len(rows) >= 5 else None


def signals(events, prices, today):
    """Two disjoint publication weeks; use the last completed close in each."""
    weeks = []
    for offset in (7, 0):
        end = today - timedelta(days=offset)
        start = (end - timedelta(days=6)).isoformat()
        group = [r for r in events if start <= (r.get("published") or "") <= end.isoformat()]
        prices_in_week = [r for r in prices if start <= r["date"] <= end.isoformat()]
        weeks.append((len(group), index([r for r in group if r.get("score") is not None]),
                      prices_in_week[-1]["adjusted"] if prices_in_week else None))
    (before, old, p0), (now, current, p1) = weeks
    trend = f"近 7 日 {now} 件，前 7 日 {before} 件"
    if before >= 5 and now >= 2 * before:
        trend += "，討論增至兩倍以上"
    if before >= 5 and now <= before / 2:
        trend += "，討論減至一半以下"
    comparison = "週樣本或行情不足，未比較"
    if p0 and p1 and old is not None and current is not None:
        delta, change = current - old, (p1 / p0 - 1) * 100
        comparison = f"週情緒變動 {delta:+.1f} 點，兩週最後一筆還原價相差 {change:+.2f}%"
        if delta * change < 0:
            comparison += "，方向背離"
    return [trend, comparison]


def timeline(events, today):
    """Per-day observed coverage and trailing 7-day sentiment. Missing scores stay null."""
    groups = defaultdict(list)
    for event in events:
        stamp = day((event.get("published") or "")[:10])
        if stamp and stamp <= today.isoformat():
            groups[stamp].append(event)
    result = []
    for i in range(89, -1, -1):
        end = today-timedelta(days=i)
        stamp = end.isoformat()
        days = [(end-timedelta(days=j)).isoformat() for j in range(7)]
        valid = [r for d in days for r in groups[d] if r.get("score") is not None]
        result.append(dict(date=stamp, observed=len(groups[stamp]), count=len(valid), index=index(valid)))
    return result


def sentiment(events, today=None):
    today = today or date.today()
    recent = []
    daily = defaultdict(list)
    for row in events:
        stamp = day((row.get("published") or "")[:10])
        if stamp and 0 <= (today - date.fromisoformat(stamp)).days < 90:
            recent.append((stamp, row))
            if row.get("score") is not None:
                daily[stamp].append(row)
    windows, heat = {}, {}
    for days in (7, 30, 90):
        start = (today - timedelta(days=days-1)).isoformat()
        dates = [d for d, r in recent if d >= start]
        group = [r for d, r in recent if d >= start]
        valid = [r for r in group if r.get("score") is not None]
        n = len(valid)
        idx = index(valid)
        label = ("未評估" if idx is None else "高度樂觀" if idx >= 60 else "偏向樂觀" if idx >= 20
                 else "高度悲觀" if idx <= -60 else "偏向悲觀" if idx <= -20 else "中性")
        counts = Counter("正向" if r["score"] > 0 else "負向" if r["score"] < 0 else "中性" for r in valid)
        sources = Counter(r.get("source") or "未知" for r in valid)
        top, size = sources.most_common(1)[0] if sources else (None, 0)
        concentration = round(100 * size / n, 1) if n and top != "未知" else None
        channels = {}
        for name in CHANNELS:
            subset = [r for r in valid if r.get("channel", channel(r)) == name]
            channels[name] = dict(count=len(subset), index=index(subset))
        trust = reliability(n)
        if n >= 5 and concentration is not None and concentration > 50:
            trust = "低可信度，來源集中"
        elif n >= 5 and concentration is None:
            trust += "，來源分布未知"
        windows[str(days)] = dict(count=n, index=idx, label=label, reliability=trust, channels=channels,
            top_source=top, concentration=concentration, effective_pct=round(100*n/len(group), 1) if group else None,
            counts={k: counts[k] for k in ("正向", "中性", "負向")})
        reports = [x for r in group for x in (r.get("reports") or [r])
                   if start <= (x.get("published") or "")[:10] <= today.isoformat()]
        heat[str(days)] = dict(count=len(group), reports=len(reports),
            first=min(dates, default=None), last=max(dates, default=None), days=len(set(dates)),
            official=sum(bool(r.get("official")) for r in group),
            unconfirmed=sum(r.get("kind") in ("投資社群討論", "尚未證實的市場傳聞") for r in group))
        if days == 30:
            topics = Counter(e.get("kind", "一般新聞") for e in group)
    return dict(windows=windows, heat=heat, topics=dict(topics.most_common()), timeline=timeline(events, today),
                daily=[dict(date=d, index=index(rows), count=len(rows)) for d, rows in sorted(daily.items())],
                method="近 7／30／90 日依發布日取樣；同網址或兩日內高度近似且數字相符的報導合併，"
                       "每事件等權。正向 +1、中性 0、負向 −1，平均乘 100。傳聞、關聯或語意不明不計分。"
                       "不足 5 筆不評估，5～19 筆低、20～49 筆中等，50 筆以上仍需核對來源。"
                       "單一來源超過一半降為低可信度。標題規則可能誤判，搜尋樣本不代表市場全體。")
