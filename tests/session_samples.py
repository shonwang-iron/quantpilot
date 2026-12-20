"""Synthetic daily observations with explicit exchange dates."""
from datetime import date, timedelta

from quantpilot.research.sessions import CALENDARS, verified


def dates(n, anchor, market="TW", *, forward=False):
    day = date.fromisoformat(str(anchor))
    result = []
    while len(result) < n:
        if day.year not in CALENDARS[market]:
            raise ValueError(f"fixture outside calendar: {day}")
        if verified(day.isoformat(), market):
            result.append(day.isoformat())
        day += timedelta(days=1 if forward else -1)
    return result if forward else result[::-1]
