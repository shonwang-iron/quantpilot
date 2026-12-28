"""Information cutoffs and revisions. Never infer a filing date from the fiscal period."""
from calendar import monthrange
import re

from .quality import day
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import math

from . import sessions
from ..domain.availability import latest as latest_time, before


def publication(row, market):
    """Latest declared release. A date without a time cannot be traded at that day's close."""
    evidence = row.get("evidence") or {}
    clocks = []
    untimed_revisions = set()
    for source in (row, evidence):
        for field in ("published_at", "filed", "published", "revised_at"):
            value = source.get(field)
            if not value:
                continue
            if not isinstance(value, str):
                return None, None
            if len(value) == 10 and day(value):
                if field == "revised_at":
                    untimed_revisions.add(value)
                clocks.append((value, None))
            else:
                instant = sessions.local_clock(value, market)
                if not instant:
                    return None, None
                clocks.append((instant.date().isoformat(), instant))
    if not clocks:
        return None, None
    stamp = max(d for d, _ in clocks)
    if stamp in untimed_revisions:
        return stamp, None
    return stamp, max((t for d, t in clocks if d == stamp and t), default=None)


def published(row):
    return publication(row, row.get("market", "US"))[0]


def reaction(row, market):
    stamp, clock = publication(row, market)
    if not stamp:
        return None
    if clock:
        return sessions.event_time({"published_at": clock.isoformat()}, market)["effective_session"]
    return sessions.next_session(stamp, market)


def utc(value, market):
    t = sessions.local_clock(value, market)
    return t.astimezone(timezone.utc).isoformat() if t else None


def available(row, market, *, historical=False, delay=0):
    """Actual local knowledge or independently evidenced, delayed historical replay."""
    stamp, clock = publication(row, market)
    ref = row.get("evidence") or {}
    if not stamp or not reaction(row, market):
        return None
    if not clock:
        clock = sessions.boundary(reaction(row, market), market, False)
    if historical:
        if not row.get("version_id") or not ref.get("url"):
            return None
        fields = [row.get("historical_available_at")]
    else:
        fields = [row.get("first_obtained") or row.get("obtained") or ref.get("obtained"),
                  row.get("computed_at") or ref.get("computed_at")]
        fields.extend(s["available_at"] for s in (row, ref) if s.get("available_at"))
        if ref.get("computed_at") and row.get("computed_at"):
            fields.append(ref["computed_at"])
    times = [sessions.local_clock(v, market) for v in fields]
    if not all(times):
        return None
    try:
        return latest_time([clock, *times], delay if historical else 0).isoformat()
    except (ValueError, OverflowError):
        return None


def period_end(period):
    if not isinstance(period, str):
        return None
    if re.fullmatch(r"\d{4}-Q[1-4]", period):
        period = period[:4]+"-"+str(3*int(period[-1])).zfill(2)
    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        period += "-"+str(monthrange(int(period[:4]), int(period[-2:]))[1])
    return day(period)


def fiscal(row):
    start, end = row.get("start"), day(row.get("period"))
    if not start:
        return True
    if not day(start) or not end or start > end:
        return False
    length = (date.fromisoformat(end)-date.fromisoformat(start)).days
    if not (75 <= length <= 105):
        return 350 <= length <= 380 or 150 <= length <= 290
    if (start[5:], end[5:]) in {("01-01","03-31"), ("04-01","06-30"), ("07-01","09-30"), ("10-01","12-31")}:
        return True
    ref = row.get("evidence") or {}
    return bool(row.get("fiscal_period") in ("Q1", "Q2", "Q3", "Q4", "FY")
                and row.get("fiscal_year") and ref.get("official") and ref.get("url"))


def units(row, market):
    name, unit = row.get("metric", "").removesuffix("_ytd"), row.get("unit")
    if name in ("pe", "pb", "ps"):
        return unit == "倍"
    if name in ("gross_margin", "operating_margin", "dividend_yield", "monthly_revenue_yoy", "roe", "roic"):
        return unit == "%"
    if name == "eps":
        return unit in (("元/股", "TWD/shares") if market == "TW" else ("USD/shares", "USD/股"))
    if name == "shares":
        return unit in ("shares", "股")
    return unit in (("元", "千元", "TWD") if market == "TW" else ("USD",))


def reason(row, cutoff, market):
    stamp, clock = publication(row, market)
    if not stamp:
        return "缺發布日或時間無效"
    if stamp > cutoff:
        return "發布晚於基準日"
    end = period_end(row.get("period"))
    if not end or end > cutoff:
        return "期間未結束或無效"
    if end > stamp:
        return "發布日早於期間結束"
    if not fiscal(row):
        return "財季缺乏依據"
    if row.get("metric") and not units(row, market):
        return "單位不符"
    if type(row.get("value")) not in (int, float) or not math.isfinite(row["value"]):
        return "數值無效"
    # Close-based exchange observations are priced on the session itself.
    valuation = (row.get("evidence") or {}).get("title") == "每日估值" and end == stamp
    effective = stamp if valuation and not clock else reaction(row, market)
    if not effective or effective > cutoff:
        return "尚未到可反應交易日"
    return ""


def eligible(row, cutoff, market):
    return not reason(row, cutoff, market)


def select(data, cutoff, market, *, decision=None, historical=False, delay=0, inclusive=False):
    """Select the latest eligible revision per metric and period, without mutating source rows."""
    local = sessions.local_clock(decision, market) if decision else None
    if local:
        cutoff = min(cutoff, local.date().isoformat())
    rows = data.get("facts", [])
    reasons, groups = {}, defaultdict(list)
    times = [None] * len(rows)
    for i, row in enumerate(rows):
        why = reason(row, cutoff, market)
        if not why and (decision is not None or historical):
            at = available(row, market, historical=historical, delay=delay)
            times[i] = at
            if not at or not local or not before(at, local, inclusive=inclusive):
                why = "當時版本或可得時間不足"
        if why:
            reasons[i] = why
            continue
        stamp, instant = publication(row, market)
        key = tuple(row.get(k) for k in ("metric", "period", "start", "unit", "period_basis"))
        groups[key].append(((stamp, instant.isoformat() if instant else ""), i))
    for versions in groups.values():
        latest = max(t for t, i in versions)
        candidates = [i for t, i in versions if t == latest]
        conflict = len({rows[i]["value"] for i in candidates}) > 1
        for t, i in versions:
            reasons[i] = ("舊版修訂" if t < latest else "同時發布數值矛盾" if conflict else
                          "重複" if i != candidates[0] else "採用")
    counts = dict(Counter(reasons.values()))
    groups_by_source = Counter(((r.get("evidence") or {}).get("source") or "未提供", reasons[i])
                               for i, r in enumerate(rows))
    accepted = [r for i, r in enumerate(rows) if reasons[i] == "採用"]
    origin = "historical_available_at" if historical else "obtained+computed_at"
    return accepted, dict(timing=dict(source=origin if decision or historical else "publication",
                          readyUtc=times, inclusive=inclusive, delay=delay if historical else 0),
                          total=len(rows), used=len(accepted), cutoff=cutoff, counts=counts,
                          groups=[[name, why, count] for (name, why), count in sorted(groups_by_source.items())],
                          reasons=[reasons[i] for i in range(len(rows))])


def known(data, cutoff, market, **kwargs):
    """Legacy as-of query includes the cutoff. Trading calls select() directly."""
    kwargs.setdefault("inclusive", True)
    return select(data, cutoff, market, **kwargs)[0]


def windows(events, research, cutoff, market):
    """Explain the 30-day publication, exchange and forward-only samples independently."""
    close = sessions.boundary(cutoff, market, True)
    counts = Counter()
    for e in events:
        stamp = day((e.get("published") or "")[:10])
        if not stamp or e.get("score") is None:
            continue
        def inside(d):
            return 0 <= (date.fromisoformat(d)-date.fromisoformat(stamp)).days < 30
        counts["research"] += int(inside(research))
        counts["leftWindow"] += int(inside(cutoff) and not inside(research))
        counts["enteredWindow"] += int(not inside(cutoff) and inside(research))
        if not inside(cutoff):
            continue
        if e.get("effective_session") and e["effective_session"] <= cutoff:
            counts["legacy"] += 1
        effective = reaction(e, market)
        if not effective or effective > cutoff:
            counts["delayed"] += 1
            continue
        counts["public"] += 1
        ready = available(e, market)
        if close and ready and datetime.fromisoformat(ready) <= close:
            counts["forward"] += 1
        elif close and (ready or any(t and t > close for t in
                (sessions.local_clock(e.get(k), market) for k in ("first_obtained", "available_at", "obtained")))):
            counts["late"] += 1
        else:
            counts["unknown"] += 1
    return dict(researchDate=research, signalDate=cutoff, counts={key: counts[key] for key in
                ("research", "public", "legacy", "forward", "delayed", "late", "unknown", "leftWindow", "enteredWindow")})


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
