"""Read-only, point-in-time series for the research workbench."""
from collections import defaultdict
from datetime import date
from math import log, sqrt
from statistics import correlation, pstdev

from . import capital, etf, industry, market, sessions
from .quality import assess, day, positive


def calendar_returns(rows, index=False):
    key = "close" if index else "adjusted"
    closing = {}
    for row in rows:
        stamp = date.fromisoformat(row["date"])
        closing[stamp.year*12+stamp.month-1] = row
    monthly = []
    yearly = []
    last = max(closing, default=None)
    for n, row in sorted(closing.items()):
        y, m = divmod(n, 12)
        if n-1 not in closing:
            continue
        def change(base):
            return dict(date=row["date"], start=base["date"], value=100*(row[key]/base[key]-1))
        monthly.append(change(closing[n-1]))
        if (m == 11 or n == last) and all(v in closing for v in range(y*12-1, n+1)):
            yearly.append(change(closing[y*12-1]))
    return dict(monthly=monthly, yearly=yearly, levels=[[r["date"], r[key]] for r in rows],
                basis="點位" if index else "還原價")


def indicators(sector, macro, cutoff):
    grouped = defaultdict(list)
    for r in sector.get("indicators", []):
        if r["date"] <= cutoff:
            grouped[(r["metric"], r["name"], r["unit"])].append(r)
    series = [r for r in sector.get("series", []) if r["date"] <= cutoff]
    for i, r in enumerate(series):
        stage, why = industry.cycle(series[:i+1], r["period"])
        grouped[("產業成長", "營收年增", "%")].append(dict(r, note=stage+" · "+why))
    for name, info in macro.items():
        ref = info.get("evidence", {})
        points = info.get("history") or [(info["date"], info["value"])]
        for stamp, value in points:
            if day(stamp) and stamp <= cutoff and capital.numeric(value):
                grouped[("總經", name, info["unit"])].append(dict(period=stamp, value=value,
                    source=ref.get("source"), url=ref.get("url"), date=None, note="資料期，未取得逐期發布日，可能含修訂"))
    return [dict(metric=k, name=name, unit=unit, points=sorted(points, key=lambda r: r["period"]))
            for (k, name, unit), points in grouped.items()]


def relations(series):
    """Compare first differences only over identical start/end pairs, never forward fill."""
    changes = {}
    for i, s in enumerate(series):
        if s["metric"] not in {"產業規模", "產業成長", "市占率", "供給", "需求", "資本支出", "總經", "庫存"}:
            continue
        # Last observation per calendar month. This also enables monthly vs daily macro comparisons.
        points = {r["period"][:7]: r["value"] for r in s["points"]}
        stamps = list(points)
        if len(stamps) >= 2 and len(changes) < 16:
            changes[i] = {(a, b): points[b]-points[a] for a, b in zip(stamps, stamps[1:])}
    cells = []
    for i, a in changes.items():
        for j, b in changes.items():
            if i >= j:
                continue
            matched = sorted(a.keys() & b.keys())
            pairs = [(a[p], b[p]) for p in matched]
            valid = len(pairs) >= 6 and all(len(set(col)) > 1 for col in zip(*pairs))
            cells.append(dict(i=i, j=j, n=len(pairs), start=matched[0][0] if pairs else None,
                              end=matched[-1][1] if pairs else None,
                              value=correlation(*zip(*pairs)) if valid else None))
    return cells


def fund_view(asset, data, saved, rows, cutoff):
    fund = data.get("fund", {})
    inputs = data.get("inputs", {})
    current = capital.fund_snapshot(data, cutoff)
    history = saved or capital.fund_history([], current)
    prices = {r["date"]: r["close"] for r in rows}
    activity = []
    for point in history.get("fund", []):
        stamp = point["date"]
        if stamp > cutoff:
            continue
        nav = point.get("nav")
        premium = 100*(prices[stamp]/nav-1) if stamp in prices and positive(nav) else None
        activity.append(dict(point, premium=premium))
    regions = defaultdict(float)
    if current.get("positions"):
        for r in fund.get("holdings", []):
            if r.get("region") and positive(r.get("weight")):
                regions[r["region"]] += r["weight"]
    aligned = (inputs.get("currency") == asset["currency"] and day(inputs.get("date"))
               and inputs["date"] <= cutoff)
    matched = (aligned and inputs.get("benchmark") and inputs["benchmark"] == fund.get("index")
               and inputs.get("basis") == "total_return")
    tracking = sorted(inputs.get("tracking", []), key=lambda r: r["date"]) if matched else []
    stats = etf.tracking(tracking, min(inputs["date"], rows[-1]["date"]), asset["market"]) if tracking and rows else None
    series = []
    if stats:
        tracking = tracking[-253:]
        for i, point in enumerate(tracking):
            nav, index = [100*(point[k]/tracking[0][k]-1) for k in ("nav", "index")]
            trailing = etf.tracking(tracking[max(0, i-60):i+1], point["date"], asset["market"])
            series.append(dict(date=point["date"], nav=nav, index=index, gap=nav-index,
                               error=trailing["error"] if trailing else None))
    peers = []
    if aligned and inputs.get("return_currency") == asset["currency"]:
        levels = inputs.get("return_levels", {})
        base = levels.get(asset["symbol"], {})
        for name, values in levels.items():
            if name == asset["symbol"]:
                continue
            dates = sorted(d for d in values.keys() & base.keys() if d <= inputs["date"])
            if len(dates) >= 2:
                a, b = dates[0], dates[-1]
                peers.append(dict(name=name, start=a, end=b, n=len(dates), own=100*(base[b]/base[a]-1),
                                  other=100*(values[b]/values[a]-1)))
    return dict(positions=[r for r in history.get("positions", []) if r["date"] <= cutoff],
                regions=dict(regions), holdingRef=fund.get("holdings_evidence"), activity=activity,
                stats=stats, tracking=series, peers=peers, ref=inputs.get("evidence") if aligned else None,
                fee=inputs.get("expense_pct") if aligned else None)


def build(report):
    asset = report["asset"]
    data = report.get("research", {}).get("data", {})
    cutoff = report["date"]
    prices, _, check = assess(asset, data, report.get("errors", []), date.fromisoformat(cutoff))
    rows = market.history_only(prices, check)
    sector = report.get("industry") or industry.analyse(asset, data, {}, cutoff)
    series = indicators(sector, data.get("macro", {}), cutoff)
    fund = fund_view(asset, data, report.get("fund_history"), rows, cutoff) if asset["type"] == "ETF" else {}
    flows = report.get("flows") or capital.institutions(data, [], cutoff)
    end = min(check["date"] or cutoff, cutoff)
    extra = data.get("capital", {})
    windows = capital.windows(rows, flows, fund.get("activity", []), extra, end)
    base = calendar_returns(rows, asset["type"] == "指數")
    history = [[r["date"], r["close"]] for r in rows[-253:]] if not check["blocks"] else []
    stable = sessions.recent(rows, asset["market"])
    base["continuousStart"] = stable[0]["date"] if stable else None
    stable = stable[-253:]
    field = "close" if asset["type"] == "指數" else "adjusted"
    logs = [log(b[field]/a[field]) for a, b in zip(stable, stable[1:])]
    return dict(windows=windows, sources=[v["evidence"] for v in extra.values()], series=series,
                relations=relations(series), fund=fund, returns=base, history=history, ref=market.evidence(data),
                volatility=100*sqrt(252)*pstdev(logs) if len(logs) >= 20 else None, sample=len(logs))
