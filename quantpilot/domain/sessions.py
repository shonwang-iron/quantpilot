"""Offline exchange dates and event times. Keep quote dates distinct from information availability."""
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
import os
from . import calendar_import
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


# Weekday closures, including settlement-only and typhoon days.
# https://www.twse.com.tw/holidaySchedule/holidaySchedule?response=html
TW = {
    2016: "0101 0204 0205 0208 0209 0210 0211 0212 0229 0404 0405 0502 0609 0610 0708 0915 0916 0927 0928 1010",
    2017: "0102 0125 0126 0127 0130 0131 0201 0227 0228 0403 0404 0501 0529 0530 1004 1009 1010",
    2018: "0101 0213 0214 0215 0216 0219 0220 0228 0404 0405 0406 0501 0618 0924 1010 1231",
    2019: "0101 0131 0201 0204 0205 0206 0207 0208 0228 0301 0404 0405 0501 0607 0809 0913 0930 1010 1011",
    2020: "0101 0121 0122 0123 0124 0127 0128 0129 0228 0402 0403 0501 0625 0626 1001 1002 1009",
    2021: "0101 0208 0209 0210 0211 0212 0215 0216 0301 0402 0405 0430 0614 0920 0921 1011 1231",
    2022: "0127 0128 0131 0201 0202 0203 0204 0228 0404 0405 0502 0603 0909 1010",
    2023: "0102 0118 0119 0120 0123 0124 0125 0126 0127 0227 0228 0403 0404 0405 0501 0622 0623 0803 0929 1009 1010",
    2024: "0101 0206 0207 0208 0209 0212 0213 0214 0228 0404 0405 0501 0610 0724 0725 0917 1002 1003 1010 1031",
    2025: "0101 0123 0124 0127 0128 0129 0130 0131 0228 0403 0404 0501 0530 0929 1006 1010 1024 1225",
    2026: "0101 0212 0213 0216 0217 0218 0219 0220 0227 0403 0406 0501 0619 0710 0925 0928 1009 1026 1225",
    2027: "0101 0202 0203 0204 0205 0208 0209 0210 0301 0405 0406 0430 0609 0915 0928 1011 1025 1224 1231",
}
# https://www.nyse.com/markets/hours-calendars
US = {
    2016: "0101 0118 0215 0325 0530 0704 0905 1124 1226",
    2017: "0102 0116 0220 0414 0529 0704 0904 1123 1225",
    2018: "0101 0115 0219 0330 0528 0704 0903 1122 1205 1225",
    2019: "0101 0121 0218 0419 0527 0704 0902 1128 1225",
    2020: "0101 0120 0217 0410 0525 0703 0907 1126 1225",
    2021: "0101 0118 0215 0402 0531 0705 0906 1125 1224",
    2022: "0117 0221 0415 0530 0620 0704 0905 1124 1226",
    2023: "0102 0116 0220 0407 0529 0619 0704 0904 1123 1225",
    2024: "0101 0115 0219 0329 0527 0619 0704 0902 1128 1225",
    2025: "0101 0109 0120 0217 0418 0526 0619 0704 0901 1127 1225",
    2026: "0101 0119 0216 0403 0525 0619 0703 0907 1126 1225",
    2027: "0101 0118 0215 0326 0531 0618 0705 0906 1125 1224",
    2028: "0117 0221 0414 0529 0619 0704 0904 1123 1225",
}
CALENDARS = {"TW": TW, "US": US}
# Taiwan traded on designated make-up Saturdays through 2018.
# https://www.cna.com.tw/news/firstnews/201812220236.aspx
TW_SPECIAL = {"2016-01-30", "2016-06-04", "2016-09-10", "2017-02-18",
              "2017-06-03", "2017-09-30", "2018-03-31", "2018-12-22"}
ONE = timedelta(days=1)
VERSION = "TW-US-2026.12.1"
REVISION = dict(base=VERSION, changes=[])
_OVERRIDES = {}
if _path := os.getenv("QUANTPILOT_CALENDAR"):
    REVISION, _OVERRIDES = calendar_import.restore(_path, VERSION, CALENDARS)
    VERSION = "calendar-" + calendar_import.digest(REVISION)


def status(day, market):
    if state := _OVERRIDES.get((market, day.isoformat())):
        return state
    if day.year not in CALENDARS[market]:
        return "未知"
    if not trading(day, market):
        return "休市"
    if market == "US" and ((day.month == 11 and day.weekday() == 4 and 23 <= day.day <= 29)
                           or (day.month, day.day) in ((7, 3), (12, 24))):
        return "半日市"
    return "開市"


def hours(day, market):
    if status(day, market) in ("未知", "休市"):
        return None, None
    if market == "TW":
        return 540, 810
    return 570, 780 if status(day, market) == "半日市" else 960


def schedule(market):
    """Freeze exchange-local dates and opening hours alongside each calendar revision."""
    zone = "Asia/Taipei" if market == "TW" else "America/New_York"
    def clock(minutes):
        return None if minutes is None else f"{minutes//60:02}:{minutes%60:02}"
    for year in CALENDARS[market]:
        day = date(year, 1, 1)
        while day.year == year:
            start, close = hours(day, market)
            yield day.isoformat(), status(day, market), zone, clock(start), clock(close)
            day += ONE


@lru_cache(maxsize=32768)
def verified(stamp, market):
    return status(date.fromisoformat(stamp), market) in ("開市", "半日市")


@lru_cache(maxsize=16384)
def trading(day, market):
    if state := _OVERRIDES.get((market, day.isoformat())):
        return state != "休市"
    if market == "TW" and day.isoformat() in TW_SPECIAL:
        return True
    return (day.year in CALENDARS[market] and day.weekday() < 5
            and f"{day.month:02}{day.day:02}" not in CALENDARS[market][day.year].split())


def missing(start, end, market):
    """Expected sessions strictly between two dates."""
    cursor, stop = date.fromisoformat(start)+ONE, date.fromisoformat(end)
    while cursor < stop:
        if trading(cursor, market):
            yield cursor.isoformat()
        cursor += ONE


def continuous(a, b, market):
    start, end = a["date"], b["date"]
    return (start < end and verified(start, market) and verified(end, market)
            and next(missing(start, end, market), None) is None)


def recent(rows, market):
    if rows and not verified(rows[-1]["date"], market):
        return []
    for i in range(len(rows)-1, 0, -1):
        if not continuous(rows[i-1], rows[i], market):
            return rows[i:]
    return rows


def audit(rows, market):
    gaps = []
    for a, b in zip(rows, rows[1:]):
        gaps.extend(missing(a["date"], b["date"], market))
    years = CALENDARS[market]
    dates = [r["date"] for r in rows]
    states = [status(date.fromisoformat(d), market) for d in dates]
    closed = [d for d, s in zip(dates, states) if s == "休市"]
    return dict(market=market, first=min(years), last=max(years), version=VERSION,
                closed=len(closed), closedDates=closed[-10:], unknown=states.count("未知"),
                halfDays=states.count("半日市"), endStatus=states[-1] if states else None,
                supported=all(int(r["date"][:4]) in years for r in rows),
                count=len(gaps), latest=gaps[-10:], consecutive=len(recent(rows, market)))


def local_clock(value, market):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if not dt.tzinfo:
            return None
    except (AttributeError, TypeError, ValueError):
        return None
    try:
        return dt.astimezone(ZoneInfo("Asia/Taipei" if market == "TW" else "America/New_York"))
    except ZoneInfoNotFoundError:
        if market == "TW":
            return dt.astimezone(timezone(timedelta(hours=8)))
        # US daylight time since 2007, boundaries expressed in UTC.
        utc = dt.astimezone(timezone.utc)
        def sunday(month, week, hour):
            first = datetime(utc.year, month, 1, hour, tzinfo=timezone.utc)
            return first+timedelta(days=(6-first.weekday()) % 7+7*(week-1))
        dst = sunday(3, 2, 7) <= utc < sunday(11, 1, 6)
        return utc.astimezone(timezone(timedelta(hours=-4 if dst else -5)))


def next_session(stamp, market):
    day = date.fromisoformat(stamp)
    if day.year not in CALENDARS[market]:
        return None
    day += ONE
    while day.year in CALENDARS[market]:
        if trading(day, market):
            return day.isoformat()
        day += ONE
    return None


def boundary(stamp, market, close=True):
    opened, closed = hours(date.fromisoformat(stamp), market)
    if opened is None:
        return None
    minutes = closed if close else opened
    local = local_clock(stamp+"T12:00:00+00:00", market)
    return local.replace(hour=minutes//60, minute=minutes%60)


def event_time(event, market):
    original = event.get("published_at") or event.get("published") or ""
    stamp = local_clock(original, market)
    try:
        day = stamp.date() if stamp else date.fromisoformat(original[:10])
    except (ValueError, TypeError):
        return {}
    effective = day
    label = "僅日期"
    if not stamp and day.year in CALENDARS[market]:
        effective += ONE
    if stamp:
        minutes = stamp.hour*60 + stamp.minute
        start, close = hours(day, market)
        if start is None:
            label = "休市"
        elif minutes >= close:
            label = "盤後"
            effective += ONE
        else:
            label = "盤前" if minutes < start else "盤中"
    while effective.year in CALENDARS[market] and not trading(effective, market):
        effective += ONE
    known = [t for t in (stamp, local_clock(event.get("available_at"), market),
                         local_clock(event.get("obtained"), market)) if t]
    supported = effective.year in CALENDARS[market] and day.year in CALENDARS[market]
    return dict(published=day.isoformat(), session=label if supported else "日曆未涵蓋",
                calendar=VERSION, day_type=status(day, market),
                effective_session=effective.isoformat() if supported else None,
                local_time=stamp.isoformat() if stamp else None,
                available_at=max(known).isoformat() if known else None)
