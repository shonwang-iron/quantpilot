"""Information cutoffs and revisions. Never infer a filing date from the fiscal period."""
from calendar import monthrange
import re

from .quality import day
from .sessions import event_time


def published(row):
    evidence = row.get("evidence") or {}
    stamps = [day((value or "")[:10]) for value in
              (row.get("filed"), row.get("published"), evidence.get("published"))
              if isinstance(value, str)]
    return max(filter(None, stamps), default=None)


def eligible(row, cutoff, market):
    when = published(row)
    source = row.get("evidence") or {}
    instant = row.get("published_at") or source.get("published_at")
    if not instant:
        instant = next((v for v in (row.get("filed"), row.get("published"), source.get("published"))
                        if isinstance(v, str) and len(v) > 10), None)
    if instant:
        timing = event_time({"published_at": instant}, market)
        if not timing.get("local_time") or not timing.get("effective_session") or timing["effective_session"] > cutoff:
            return False
        when = when or timing["published"]
    if not when or when > cutoff:
        return False
    period = row.get("period") or ""
    if not isinstance(period, str):
        return False
    if re.fullmatch(r"\d{4}-Q[1-4]", period):
        period = period[:4]+"-"+str(3*int(period[-1])).zfill(2)
    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        period += "-"+str(monthrange(int(period[:4]), int(period[-2:]))[1])
    return not period or bool(day(period) and period <= cutoff)


def known(data, cutoff, market):
    return [r for r in data.get("facts", []) if eligible(r, cutoff, market)]


def revisions(data, previous, cutoff):
    """Compare common observations only. A changed adjustment may be a corporate action."""
    quotes = {r["date"]: [r["close"], r["adjusted"]] for r in data.get("prices", [])
              if day(r.get("date")) and r["date"] <= cutoff and "close" in r and "adjusted" in r}
    quotes = {k: quotes[k] for k in sorted(quotes)[-252:]}
    facts = {}
    for r in data.get("facts", []):
        key = "/".join(str(r.get(k) or "") for k in ("metric", "period", "start", "unit"))
        facts[key] = r.get("value")
    latest = {"quotes": quotes, "facts": facts}
    changes = []
    for series, records in latest.items():
        old = (previous or {}).get(series, {})
        for key in sorted(records.keys() & old.keys(), reverse=True):
            if old[key] != records[key]:
                changes.append(dict(series=series, key=key, before=old[key], after=records[key]))
    return latest, dict(compared=bool(previous), count=len(changes), examples=changes[:8])
