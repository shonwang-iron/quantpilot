"""Versioned exchange-local clocks for forward journals. No network or global calendar swaps."""
from bisect import bisect_right
from datetime import date, timedelta

from .. import catalog
from ...research import sessions


class Calendar:
    def __init__(self, market, version, rows):
        self.market, self.version = market, version
        self.VERSION = version
        self.rows = tuple(rows)
        self.digest = catalog.digest([market, version, self.rows])
        self.days = {day: values for day, *values in self.rows}
        self.opens = [d for d, values in self.days.items() if values[0] in ("開市", "半日市")]
        if not self.opens or (date.fromisoformat(self.rows[-1][0])-date.fromisoformat(self.rows[0][0])).days+1 != len(self.days):
            raise ValueError("日曆快照不完整，請核對本機備份")
        self._open = set(self.opens)

    def verified(self, stamp, market):
        return market == self.market and stamp in self._open

    def target(self, stamp, days):
        if stamp not in self._open:
            return None
        i = bisect_right(self.opens, stamp) + days - 1
        return self.opens[i] if i < len(self.opens) else None

    def next_session(self, stamp, market):
        return self.target(stamp, 1) if self.market == market else None

    def continuous(self, a, b, market):
        return self.next_session(a["date"], market) == b["date"]

    def boundary(self, stamp, market, close=True):
        if not self.verified(stamp, market):
            return None
        hour, minute = map(int, self.days[stamp][3 if close else 2].split(":"))
        local = sessions.local_clock(stamp+"T12:00:00+00:00", market)
        return local.replace(hour=hour, minute=minute)


def current(market):
    return Calendar(market, sessions.VERSION, sessions.schedule(market))


def _rows(con, market, version):
    return con.execute("SELECT day,status,timezone,opens,closes FROM sessions "
                       "WHERE market=? AND calendar=? ORDER BY day", (market, version)).fetchall()


def remember(con, calendar):
    """Use the existing sessions table in the same transaction as the journal write."""
    rows = _rows(con, calendar.market, calendar.version)
    if rows:
        if tuple(rows) != calendar.rows:
            raise ValueError("相同版本的交易日曆內容不符，不可覆蓋")
    else:
        con.executemany("INSERT INTO sessions VALUES (?,?,?,?,?,?,?)",
                        ((calendar.version, calendar.market, *row) for row in calendar.rows))


def load(con, market, version, digest=None):
    rows = _rows(con, market, version)
    if not rows:
        if not digest and version == sessions.VERSION:
            return current(market)  # Legacy account created before snapshots were mandatory.
        raise ValueError("找不到原交易日曆 "+version+"，請從本機備份核對，暫停接續")
    saved = Calendar(market, version, rows)
    if digest and saved.digest != digest:
        raise ValueError("原交易日曆校驗失敗，請核對本機備份")
    return saved


def compare(old, new, start, end, *, signal=None, days=1, target=None, lag=0):
    """Compare every intervening date, including added sessions and outstanding settlement."""
    old_target = new_target = old_due = new_due = None
    reason = ""
    if signal:
        old_target = old.target(signal, days)
        new_target = new.target(signal, days)
        old_due = old.target(old_target, lag)
        new_due = new.target(new_target, lag)
        if not all((old_target, new_target, old_due, new_due)):
            reason = "指定日期或交割日超出已核對的交易日曆"
        elif old_target != target:
            reason = "原日曆與已登記日期不符"
        elif new_target != target or old_due != new_due:
            reason = "指定日期或交割日異動，保留原始紀錄，不改期"
        end = max(d for d in (end, target, old_due, new_due) if d)
    changes = []
    cursor = date.fromisoformat(start)
    while cursor.isoformat() <= end:
        stamp = cursor.isoformat()
        before, after = old.days.get(stamp), new.days.get(stamp)
        if not before or not after or before != after:
            changes.append(dict(date=stamp, before=before, after=after))
        cursor += timedelta(days=1)
    if changes and not reason:
        reason = "開休市、時區或開收盤時刻異動，須核對原始紀錄"
    report = dict(before=old.version, after=new.version, start=start, end=end,
                  oldTarget=old_target, newTarget=new_target, oldDue=old_due, newDue=new_due,
                  changes=changes, reason=reason, compatible=not reason)
    report["signature"] = catalog.digest([old.digest, new.digest, report])
    return report


def unavailable(version, reason):
    return dict(before=version, after=sessions.VERSION, reason=str(reason), compatible=False, changes=[])


def for_account(account, old, new):
    pending = account["pending"]
    lag = account["settings"]["rules"][0]["settlement"]
    start, end = account["daily"][0]["date"], account["last"]["date"]
    # Already filled orders still depend on their original settlement dates.
    fills = [row["fill"] for row in account["orders"] if row.get("fill")]
    if any(not f["due"] for f in fills):
        return unavailable(old.version, "原交割日未涵蓋，需先核對")
    end = max([end]+[f["due"] for f in fills])
    args = dict(signal=pending["order"]["signal"], target=pending["target"], lag=lag) if pending else {}
    review = compare(old, new, start, end, **args)
    changed = [row["date"] for row in review["changes"]]
    affected = []
    for row in account["orders"]:
        signal = row["order"]["signal"]
        waiting = pending and row["id"] == pending["orderId"]
        due = review["oldDue"] if waiting else (row.get("fill") or {}).get("due")
        if any(signal <= d <= (due or row["target"]) for d in changed) or (waiting and review["reason"]):
            affected.append(dict(id=row["id"], signal=signal, target=row["target"], due=due))
    return dict(review, affectedOrders=affected)
