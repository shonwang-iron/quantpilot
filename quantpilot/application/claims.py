"""Evidence checks on immutable local documents. Never fetch or interpret a citation as proof."""
from datetime import date, datetime
from hashlib import sha256
import re
import unicodedata
from urllib.parse import urlsplit


def identity(url):
    # Ignore tracking links, anchors and protocol variants for independence checks.
    parts = urlsplit(url)
    return (parts.hostname or "").lower().removeprefix("www."), parts.path.rstrip("/")


def audit(subject, excerpts, urls, cutoff, domain):
    """Require an independent counterexample for this specific assertion."""
    rows, issues = [], []
    allowed = set(urls)
    for e in excerpts:
        try:
            url, original, stance = (e[k] for k in ("url", "original", "stance"))
            snippet = e["excerpt"].strip()
            available = datetime.fromisoformat(e["available_at"])
            published = date.fromisoformat(e["published"])
            if (url not in allowed or not domain(url) or not domain(original)
                    or not available.tzinfo or available > cutoff or published > available.date()
                    or stance not in ("支持", "反證") or not snippet):
                raise ValueError
            key = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC",snippet).casefold())
            if not key:
                raise ValueError
            rows.append(dict(stance=stance, url=url, original=original, excerpt=snippet,
                             published=published.isoformat(), available_at=available.isoformat(),
                             digest=sha256(key.encode()).hexdigest()))
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            issues.append("來源未列入引用、原件或片段缺漏，或時間晚於快照")
    support = [r for r in rows if r["stance"] == "支持"]
    counter = [r for r in rows if r["stance"] == "反證"]
    if not support:
        issues.append("缺少支持主張的原文")
    if not counter:
        issues.append("缺少反證原文")
    if support and counter and not any(
            a["digest"] != b["digest"] and identity(a["original"]) != identity(b["original"])
            and domain(a["original"]) != domain(b["original"]) and domain(a["url"]) != domain(b["url"])
            for a in support for b in counter):
        issues.append("同源轉載或重複片段，缺少獨立反證")
    if not subject.strip():
        issues.append("主張空白")
    return dict(subject=subject, evidence=rows, gaps=list(dict.fromkeys(issues)), ready=not issues)
