"""Versioned observations for publication-based research and recorded decisions."""
from datetime import timezone

from ..quant import catalog
from . import availability, sessions


def identify(row):
    ref = row.get("evidence") or {}
    fields = ("metric", "value", "unit", "period", "start", "period_basis", "version_id",
              "filed", "issued", "published", "published_at", "url", "title", "kind", "source", "event_date")
    return catalog.digest([[row.get(k) for k in fields], [ref.get(k) for k in fields]])


def observe(data, previous, region):
    """Remember first processing for each content revision, not merely each URL."""
    seen = dict(previous.get("versions") or {})
    for category in ("facts", "monthly", "events"):
        for r in data.get(category, []):
            ref = r.get("evidence") or {}
            key = identify(r)
            first = r.get("first_obtained") or r.get("obtained") or ref.get("obtained")
            if first and availability.utc(first, region):
                seen.setdefault(key, [first, r.get("computed_at") or catalog.now()])
                r["first_obtained"], r["computed_at"] = seen[key]
    return seen


def category(row):
    title = row.get("title") or ""
    if any(s in title.lower() for s in ("法說", "earnings call", "investor conference")):
        return "earnings_call"
    if any(s in title.lower() for s in ("財測", "guidance", "業績展望")):
        return "guidance"
    return "classified"


def record(row, region, category, reason):
    ref = row.get("evidence") or {}
    stamp, instant = availability.publication(row, region)
    first = row.get("first_obtained") or row.get("obtained") or ref.get("obtained")
    ready = availability.available(row, region)
    return dict(id=identify(row), category=category, metric=row.get("metric") or row.get("kind"),
                filed=row.get("filed"), issued=row.get("issued"),
                period=row.get("period") or row.get("event_date"), start=row.get("start"),
                unit=row.get("unit"), value=row.get("value"), title=row.get("title"),
                published=stamp, publishedUtc=instant.astimezone(timezone.utc).isoformat() if instant else None,
                reaction=availability.reaction(row, region), first=first, firstUtc=availability.utc(first, region),
                computedUtc=availability.utc(row.get("computed_at"), region), availableUtc=ready,
                source=ref.get("source") or row.get("source"), url=ref.get("url") or row.get("url"),
                revision=row.get("version_id"), status=reason, formula=row.get("formula"),
                numerator=row.get("numerator"), denominator=row.get("denominator"))


def ledger(asset, data, report):
    region = asset["market"]
    audit = report["quality"]["factAudit"]
    for r, status in zip(data.get("facts", []), audit["reasons"]):
        yield record(r, region, "fact", status)
    for r in data.get("monthly", []):
        row = dict(r, metric="monthly_revenue", unit="千元")
        yield record(row, region, "monthly", availability.reason(row, audit["cutoff"], region) or "採用")
    for r in data.get("events", []):
        yield record(r, region, "event", "來源原始分類")
    for r in report["events"]:
        yield record(r, region, category(r), r.get("category"))
    metrics = list(report.get("model", {}).get("metrics", []))
    for name, item in report.get("calculations", {}).items():
        metrics.append(dict(name=name, **{k: v for k, v in item.items() if k != "evidence"}))
    for metric in metrics:
        yield dict(id=catalog.digest(metric), category="derived", metric=metric["name"], period=metric["period"],
                   unit=metric["unit"], value=metric["value"], formula=metric["method"], formulaVersion=1,
                   operands=metric.get("operands"), numerator=metric.get("numerator"),
                   denominator=metric.get("denominator"),
                   computedUtc=report.get("computed_at"), availableUtc=report.get("computed_at"))
    for r in data.get("guidance", []) + data.get("earnings_calls", []):
        yield record(r, region, "outlook", "前瞻資料，與財報實績分開")


def audit_summary(asset, data, cutoff):
    market = asset["market"]
    close = sessions.boundary(cutoff, market)
    actual = availability.known(data, cutoff, market, decision=close.isoformat(), inclusive=False) if close else []
    return dict(signalCount=len(actual), signalClose=close.isoformat() if close else None)
