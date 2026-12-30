"""Version-pinned daily rows using the same quality gate and OHLC transform as V1."""
from datetime import date, datetime, timezone
from hashlib import sha256
import hmac
import json

from .contracts import Problem, Query, ZONES
from ..domain import sessions
from ..quant import catalog
from ..research import intelligence, market, workspace


def snapshot(root, key, stamp, as_of, linked=False, workspace_view=False, diagnostics=None):
    path = root / key / stamp / "report.json"
    page = path.with_name("dashboard.html")
    if path.resolve() != path or page.resolve() != page or not path.is_file() or not page.is_file():
        raise Problem("NOT_FOUND", "versions")
    if as_of and datetime.strptime(stamp, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc) > as_of:
        raise Problem("SNAPSHOT_CHANGED", "asOf")
    raw = path.read_bytes()
    # Re-read and pin every page to the report bytes. On a cache hit a plain
    # OHLC request does not need to decode the report or rebuild its evidence.
    report = json.loads(raw) if linked else None
    digest = sha256(raw).hexdigest()
    def build():
        return workspace.history_snapshot(report if linked else json.loads(raw), key, technical=linked)
    base = diagnostics.history((digest,key,linked,sessions.VERSION),build) if diagnostics else build()
    if workspace_view:
        from ..research import chart_evidence, technicals
        if base["asset"]["type"] == "指數":
            base["rows"] = [dict(r, adjusted=r["close"]) for r in base["rows"]]
            base["line"] = technicals.timeline(base["rows"], market=key[:2])
        base["workspace"] = chart_evidence.project(root, key, report, base)
    if linked:
        mood = (report.get("sentiment") or {}).get("timeline") or intelligence.timeline(
            report.get("events", []), date.fromisoformat(base["asof"]))
        scores = {m["date"]: m["index"] for m in mood if m.get("count")}
        closes = {r["date"]: r["close"] for r in base["bench"]}
        # Warm up on the full, quality-checked history. Join on local session, never forward-fill.
        base["linked"] = {t["date"]: dict(macd=t.get("histogram"), rsi=t.get("rsi"),
                          mood=scores.get(t["date"]), benchmark=closes.get(t["date"]))
                          for t in base["line"]}
        if workspace_view:
            from ..research.layouts import OPTIONS
            lengths = [int(k[3:]) for k in OPTIONS["rsi"] if k != "rsi"]
            counts = {m["date"]: m.get("count") for m in mood}
            strength = technicals.workspace_rsi(base["rows"], key[:2], lengths)
            for t, values in zip(base["line"], strength, strict=True):
                day = t["date"]
                base["linked"][day].update(dif=t.get("dif"), signal=t.get("signal"), count=counts.get(day),
                                           **{f"rsi{n}": value for n, value in values.items()})
    return base, digest


def query(root, body, secret, diagnostics=None):
    req = Query.parse(body)
    records, sources, hashes, linked = [], {}, {}, {}
    first, end = req.start.isoformat(), req.end.isoformat()
    calendars = {}
    for key in req.symbols:
        base, hashes[key] = snapshot(root, key, req.versions[key], req.as_of, req.linked, req.workspace, diagnostics)
        asset, region = base["asset"], key[:2]
        if req.comparison and (asset["type"] not in ("股票", "ETF") or
                               asset["currency"] != ("TWD" if region == "TW" else "USD")):
            raise Problem("UNSUPPORTED_BASIS", "comparison")
        if req.workspace and asset["type"] != "指數" and req.basis != "adjusted":
            raise Problem("UNSUPPORTED_BASIS", "basis")
        if asset["type"] == "指數" and req.basis != "raw":
            raise Problem("UNSUPPORTED_BASIS", "basis")
        bars = {r["date"]: r for r in base["rows"] if first <= r["date"] < end}
        if region not in calendars:
            calendars[region] = {day: state for day, state, *_ in sessions.schedule(region)
                                 if first <= day < end and state in ("開市", "半日市")}
        calendar = calendars[region]
        for day in sorted(bars.keys() | calendar.keys()):
            records.append((day, key, calendar.get(day, "未知"), bars.get(day)))
        sources[key] = dict(source=base["source"].get("source") or "研究快照日線",
                            date=base["asof"], unit="點" if asset["type"] == "指數" else asset["currency"],
                            zone=ZONES[region], sha256=hashes[key],
                            calendarComplete=all(y in sessions.CALENDARS[region] for y in
                                (req.start.year, (req.end-sessions.ONE).year)))
        if req.workspace:
            hashes[key] = catalog.digest([hashes[key], base["workspace"]])
            sources[key]["projection"] = hashes[key]
            if "cursor" not in body:
                sources[key]["workspace"] = base["workspace"]
        if req.linked:
            linked[key] = base["linked"]
            sources[key].update(benchmark=base["index"]["name"],
                                benchmarkSource=base["benchRef"].get("source") or "快照基準")
    records.sort()
    # The marker covers the last (session,symbol), filters and actual report bytes.
    scope = catalog.digest([hashes, sessions.VERSION, {k: v for k, v in body.items() if k != "cursor"}])

    def marker(pos):
        key = catalog.encode([scope, pos, records[pos-1][:2]]).encode()
        return str(pos)+"."+hmac.digest(secret, key, "sha256").hex()

    offset = 0
    if "cursor" in body:
        cursor = body["cursor"]
        if not isinstance(cursor, str) or not cursor.isascii() or len(cursor) > 80:
            raise Problem(field="cursor")
        try:
            offset = int(cursor.partition(".")[0])
        except ValueError:
            raise Problem(field="cursor") from None
        if not 0 < offset < len(records) or not hmac.compare_digest(marker(offset), cursor):
            raise Problem("SNAPSHOT_CHANGED", "cursor")
    page = records[offset:offset+req.limit]
    after = offset + len(page)
    data = dict(bars=[], missing=[], sessions=[])
    for day, key, state, row in page:
        data["sessions"].append([day, key, state])
        if row is None:
            data["missing"].append([day, key])
        else:
            item = dict(symbol=key, row=market.bar(row, req.basis))
            if req.linked:
                item["linked"] = linked[key][day]
            data["bars"].append(item)
    warnings = [] if data["bars"] else ["NO_DATA"]
    if data["missing"]:
        warnings.append("MISSING_SESSIONS")
    if any(not s["calendarComplete"] for s in sources.values()):
        warnings.append("UNKNOWN_CALENDAR")
    return dict(rev=req.rev, version=req.versions, status="ok" if data["bars"] else "empty",
                data=data, warnings=warnings, meta=dict(sources=sources, calendar=sessions.VERSION,
                basis=req.basis, nextCursor=marker(after) if after < len(records) else None))
