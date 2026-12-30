"""Disclosure-aware desktop projections. No report mutations or network I/O."""
from collections import defaultdict
from datetime import date, timedelta
import re
import sqlite3

from . import (availability, etf_inputs, event_inputs, event_stream, event_study,
               industry, intelligence, sessions)
from .quality import day

LABELS = {"revenue": "營收", "eps": "每股盈餘", "net_income": "淨利", "pe": "本益比",
          "pb": "股價淨值比", "ps": "股價營收比", "operating_margin": "營業利益率",
          "monthly_revenue": "月營收", "operating_cash_flow": "營業現金流"}


def reference(row):
    ref = row.get("evidence") or {}
    url = row.get("url") or ref.get("url")
    return dict(source=row.get("source") or ref.get("source") or "未提供",
                url=url if industry.safe_url(url) else None)


def timing(row, region):
    """Keep public reaction distinct from the later known or revised version."""
    stamp, clock = availability.publication(row, region)
    if not stamp:
        return None
    public = clock.isoformat() if clock else stamp
    info = sessions.event_time(dict(published_at=public), region)
    reaction = info.get("effective_session")
    if not reaction:
        return None
    clocks = [clock] if clock else []
    for source in (row, row.get("evidence") or {}):
        for name in ("historical_available_at", "first_obtained", "obtained", "computed_at", "available_at"):
            value = source.get(name)
            if not value:
                continue
            instant = sessions.local_clock(value, region)
            if not instant:
                if not day(value):
                    return None
                after = sessions.next_session(value, region)
                instant = sessions.boundary(after, region, False) if after else None
            if not instant:
                return None
            clocks.append(instant)
    known = max(clocks).isoformat() if clocks else None
    eligible = sessions.event_time({"published_at": known}, region).get("effective_session") if known else reaction
    if not eligible:
        return None
    return dict(**reference(row), published=public, available=known, reaction=reaction,
                session=info["session"], ready=max(reaction, eligible))


def stock_cards(data, region, end, flows):
    cards = []
    def add(section, name, row, period, value, unit):
        stamp = timing(row, region)
        if not stamp or stamp["ready"] > end or type(value) not in (float, int):
            return
        if isinstance(period, str) and day(period) and period > stamp["ready"]:
            return
        cards.append(dict(section=section, name=name, period=period, value=value, unit=unit, **stamp))

    for row in [*data.get("facts", []), *data.get("signals", {}).get("facts", [])]:
        metric = row.get("metric")
        if metric in LABELS and availability.eligible(row, end, region):
            add("估值" if metric in ("pe", "pb", "ps") else "財報", LABELS[metric], row,
                row["period"], row["value"], row["unit"])
    for source in ("industry", "signals", "event_batches"):
        block = data.get(source) or {}
        for key in ("series", "indicators"):
            for row in block.get(key, []):
                item = dict(row, published=row.get("published") or row.get("date"))
                add("產業", row.get("name") or row.get("metric") or "產業營收年增率",
                    item, row.get("period"), row.get("value"), row.get("unit") or "%")
    for row in [*flows, data.get("institutions") or {}]:
        for name, value in (row.get("net_shares") or {}).items():
            add("籌碼", name, row, row.get("date"), value, "股")
    for name, row in (data.get("macro") or {}).items():
        add("總經", name, row, row.get("date"), row.get("value"), row.get("unit") or "單位未列")
    return cards


def news(data, asset, end):
    region = asset["market"]
    candidates, omitted = [], 0
    for raw in event_stream.headlines(data):
        row = dict(raw)
        if row.get("origin") == "AI" or not reference(row)["url"] or not row.get("title"):
            omitted += 1
            continue
        if re.search(r"傳聞|傳言|未證實|rumou?r", row["title"], re.I):
            row["kind"] = "尚未證實的市場傳聞"
        row["url"] = reference(row)["url"]
        stamp = timing(row, region)
        if not stamp or stamp["ready"] > end:
            omitted += 1
            continue
        parsed = intelligence.prepare_events([row], asset=asset)
        if not parsed or not parsed[0]["relevant"]:
            omitted += 1
            continue
        entry = parsed[0]
        entry["_key"] = intelligence.title_key(entry)
        category = ("傳聞" if entry["tier"] == "D" else "官方證實" if row.get("official") is True
                    else "市場預期" if row.get("kind") == "法人及分析師觀點" else "未證實")
        original = dict(**stamp, title=entry["title"], category=category, score=entry["score"],
                        occurred=row.get("event_date"), kind=row.get("kind") or "新聞")
        candidates.append((entry, original))
    # Earliest available lead stays fixed. Later syndications do not move the event backwards.
    groups, by_url, near = [], {}, defaultdict(list)
    for row, original in sorted(candidates, key=lambda pair: (pair[1]["ready"], pair[1]["published"])):
        ordinal = date.fromisoformat(row["published"]).toordinal()
        group = by_url.get(row["url"])
        if group is None:
            group = next((g for d in range(ordinal-2, ordinal+3) for old, g in near[d]
                          if intelligence.same_event(row, old)), None)
        if group is None:
            group = dict(type="新聞", day=original["ready"], originals=[])
            groups.append(group)
            near[ordinal].append((row, group))
        by_url[row["url"]] = group
        if original not in group["originals"]:
            group["originals"].append(original)
    return groups, omitted


def windows(groups, sampled, end):
    result = {}
    for n in (7, 30, 90):
        days = {(date.fromisoformat(end)-timedelta(days=i)).isoformat() for i in range(n)}
        population = [g for g in groups if g["day"] in days]
        leads = [g["originals"][0] for g in population]
        raw = [o for g in groups for o in g["originals"] if o["ready"] in days]
        valid = [r for r in leads if r["score"] is not None]
        seen = sampled | {o["published"][:10] for o in raw}
        result[str(n)] = dict(count=len(leads), raw=len(raw), scored=len(valid), index=intelligence.index(valid),
                              sources=sorted({o["source"] for o in raw}), missing=sorted(days-seen))
    return result


def reactions(events, base, region, end):
    dates = [r["date"] for r in base["rows"]]
    positions = {d: i for i, d in enumerate(dates)}
    returns = event_study.series(base["rows"], region, end)
    market = event_study.series(base["bench"], region, end)
    results = {}
    for d in {e["day"] for e in events}:
        maturity = d
        for _ in range(5):
            maturity = sessions.next_session(maturity, region) if maturity else None
        if not maturity or maturity > end:
            results[d] = dict(maturity=maturity, gap="五日觀察窗未到期" if maturity else "交易日曆不足")
            continue
        if d not in positions:
            continue
        row = event_study.window(dates, positions[d], 5, returns, market, {}, region, 1)
        if isinstance(row, str):
            results[d] = dict(gap=row, maturity=maturity)
        else:
            results[d] = dict(maturity=maturity, gap=row["controlGap"], day=row.get("ar0"), car=row["car"],
                              start=row["start"], end=row["end"])
    return results


def project(root, key, report, base):
    asset, end = base["asset"], base["asof"]
    region, kind = asset["market"], asset["type"]
    data = dict(report.get("research", {}).get("data") or {})
    if not data.get("events"):
        data["events"] = [original for event in report.get("events", [])
                          for original in (event.get("reports") or [event])]
    notes = []
    try:
        signals, _ = event_inputs.read(root, key)
        if signals:
            data["signals"] = signals
        event_inputs.attach(root, key, data)
    except (ValueError, sqlite3.Error, OSError):
        notes.append("本機補充資料無法核對，來源涵蓋可能不足。")
    groups, omitted = news(data, asset, end)
    sampled = event_stream.sampled(data)
    result = dict(type=kind, events=groups, sampled=sorted(d for d in sampled if day(d) and d<=end),
                  coverage=windows(groups, sampled, end),
                  omitted=omitted, notes=notes, asOf=end)
    if kind == "股票":
        result["cards"] = stock_cards(data, region, end, report.get("flows") or [])
        for card in result["cards"]:
            if card["section"] == "財報":
                item = dict(card, title=card["name"]+" · "+card["period"], occurred=None, category="財報申報")
                groups.append(dict(type="財報", day=card["ready"], originals=[item]))
    elif kind == "ETF":
        result["fund"] = etf_inputs.history(root, asset, data, end)
    result["reactions"] = reactions(groups, base, region, end)
    return result
