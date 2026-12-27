"""Comparable, dated chart series from the selected report. No writes to saved research."""

import re
from collections import defaultdict
from datetime import date
from math import isfinite

from . import availability, etf, holdings as disclosure, market, valuation
from .quality import day, positive
from .sampling import history_rows


def period_end(period):
    if period and re.fullmatch(r"\d{4}-Q[1-4]", period):
        return period[:5]+("03-31", "06-30", "09-30", "12-31")[int(period[-1])-1]
    return period or ""


def valid(v):
    return type(v) in (int, float) and isfinite(v)


def reference(r):
    return {k: r.get(k) for k in ("source", "url", "published")}


def company(asset, data, facts, cutoff):
    groups = defaultdict(dict)
    financial = any(x in (asset.get("sector") or "") for x in ("金融", "保險", "銀行", "證券"))
    refs = {}
    money = "元" if asset["market"] == "TW" else "USD"

    def put(key, basis, unit, period, value, ref, **extra):
        if not valid(value) or not period or period_end(period) > cutoff:
            return
        url = ref.get("url") or ref.get("source")
        if url:
            refs[url] = reference(ref)
        groups[key, basis, unit][period] = dict(date=period, value=value, ref=url, **extra)

    sources = {r.get("kind"): r for r in data.get("sources", [])}
    for row in data.get("monthly", []):
        if availability.eligible(row, cutoff, asset["market"]):
            put("monthly_revenue", "月度", "千元", row["period"], row["value"], sources.get("月營收", {}))
    for row in data.get("multiples", []):
        put("dividend_yield", "月末", "%", row["date"], row.get("dividend_yield"), sources.get("歷史估值", {}))
    price_ref = market.evidence(data)
    for action in price_ref.get("actions", []):
        if action["kind"] == "dividends":
            put("dividend", "每股除息", money+"/股", action["date"], action["value"], price_ref)

    facts = availability.known({"facts": facts}, cutoff, asset["market"])
    recorded = {(r["metric"], r["period"]): r["value"] for r in facts}
    pairs = defaultdict(dict)
    for r in history_rows(facts, full=True):
        key, unit, end, start = r["metric"], r["unit"], r["period"], r.get("start")
        kind = r["basis"]
        ref = r.get("evidence", {})
        if key == "monthly_revenue":
            put(key, kind, unit, end, r["value"], ref, yoy=recorded.get(("monthly_revenue_yoy", end)))
        if key == "dividend_yield":
            put(key, "當日", unit, end, r["value"], ref)
        if kind not in ("單季", "年度", "累計"):
            continue
        if kind == "累計":
            kind = "累計至 " + (end[-2:] if "-Q" in end else end[5:7]+" 月")
        key = key.removesuffix("_ytd")
        if key in ("revenue", "eps", "gross_margin", "operating_margin", "operating_cash_flow", "capex", "dividends"):
            value = abs(r["value"]) if key in ("capex", "dividends") else r["value"]
            put(key, kind, unit, end, value, ref, yoy=r["yoy"] if key in ("eps", "revenue") else None)
        pairs[kind, start, end, unit][key] = r

    for (kind, _, end, unit), rows in pairs.items():
        for key, target in (("gross_profit", "gross_margin"), ("operating_income", "operating_margin")):
            revenue = rows.get("revenue", {}).get("value")
            if not financial and key in rows and positive(revenue):
                put(target, kind, "%", end, rows[key]["value"]*100/revenue, rows[key].get("evidence", {}))
        if not financial and "operating_cash_flow" in rows and "capex" in rows:
            put("fcf", kind, unit, end, rows["operating_cash_flow"]["value"]-abs(rows["capex"]["value"]),
                rows["operating_cash_flow"].get("evidence", {}))

    flows, balances, _ = valuation.years(facts, asset["market"], cutoff)
    for end, flow in flows.items():
        prior = next((b for d, b in balances.items() if 350 <=
                      (date.fromisoformat(end)-date.fromisoformat(d)).days <= 380), {})
        current = balances.get(end, {})
        ref = next((r.get("evidence", {}) for r in facts if r["period"] == end and
                    r["metric"] in ("net_income", "operating_income")), {})
        avgs = {k: (current[k]+prior[k])/2 for k in current.keys() & prior.keys()}
        if positive(avgs.get("equity")) and "net_income" in flow:
            put("roe", "年度", "%", end, 100*flow["net_income"]/avgs["equity"], ref)
        if not financial and {"equity", "cash", "debt"} <= avgs.keys() and positive(flow.get("pretax")):
            capital = avgs["equity"]+avgs["debt"]-avgs["cash"]
            tax = flow.get("tax", -1)/flow["pretax"]
            if capital > 0 and 0 <= tax <= 1 and "operating_income" in flow:
                put("roic", "年度", "%", end, 100*flow["operating_income"]*(1-tax)/capital, ref)

    series = []
    for (key, kind, unit), points in groups.items():
        ordered = [points[k] for k in sorted(points)]
        for i, point in enumerate(ordered):
            stamp = point["date"]
            if kind == "月度" and stamp[:4].isdigit() and not valid(point.get("yoy")):
                last = points.get(str(int(stamp[:4])-1)+stamp[4:], {}).get("value")
                if last:
                    point["yoy"] = 100*(point["value"]-last)/abs(last)
            if i and kind == "單季" and key in ("revenue", "eps"):
                prev = ordered[i-1]
                a, b = period_end(stamp), period_end(prev["date"])
                if day(a) and day(b) and prev["value"] and 75 <= (
                        date.fromisoformat(a)-date.fromisoformat(b)).days <= 105:
                    point["qoq"] = 100*(point["value"]-prev["value"])/abs(prev["value"])
        series.append(dict(key=key, basis=kind, unit=unit, points=ordered[-60:]))
    return dict(series=series, refs=refs, valuationRef=reference(sources.get("歷史估值", {})))


def fund_profile(data, rows, cutoff, currency, region="TW", asset=None):
    cutoff = min(cutoff, rows[-1]["date"]) if rows else cutoff
    fund = disclosure.view(asset, data.get("fund", {}), cutoff)
    inputs = data.get("inputs", {})
    hold = fund.get("holdings_evidence", {})
    available = bool(fund["audit"]["weights"])
    holdings = fund["audit"]["weights"]
    sectors = defaultdict(float)
    names = {}
    for r in fund.get("holdings", []):
        symbol = (r.get("symbol") or "").strip().upper()
        if symbol in holdings and positive(r.get("weight")):
            names[symbol] = r.get("name")
            if r.get("sector"):
                sectors[r["sector"]] += r["weight"]
    top = sorted(holdings, key=holdings.get, reverse=True)[:10]
    index = fund.get("index")
    flow = fund.get("flow", {})
    premium = None
    if rows and flow.get("evidence", {}).get("published") == rows[-1]["date"] and positive(flow.get("nav")):
        premium = 100*(rows[-1]["close"]/flow["nav"]-1)
    paired = data.get("etf_tracking", inputs)
    tracking, reason = etf.benchmark_check(fund, paired, cutoff, currency, region)
    fee, fee_ref = etf.fee_info(fund, inputs, cutoff, currency, asset)
    return dict(index=index, holdings=reference(hold) if available else {}, weight=sum(holdings.values()) if holdings else None,
                top=[[k, names.get(k), holdings[k]] for k in top], sectors=dict(sectors), premium=premium,
                flow=reference(flow.get("evidence", {})), profile=fund.get("profile", {}),
                fee=fee, feeRef=fee_ref, trackingReason=reason,
                inputs=reference(paired.get("evidence", {})), tracking=tracking,
                benchmarkUrl=paired.get("benchmark_url"), history=data.get("etf_history", []),
                audit=fund["audit"], localNotes=data.get("etf_notes", []))


def profile(asset, data, facts, rows, cutoff):
    if asset["type"] == "ETF":
        return fund_profile(data, rows, cutoff, asset["currency"], asset["market"], asset)
    if asset["type"] == "指數":
        inputs = data.get("inputs", {})
        if rows and inputs.get("date") == rows[-1]["date"]:
            return {**{k: inputs[k] for k in ("pe", "pb") if positive(inputs.get(k))},
                    "evidence": reference(inputs.get("evidence", {}))}
        return {}
    return company(asset, data, facts, cutoff)


def relative(base, selected, window, errors):
    """Align by intersection first. Never mix adjusted equity returns and a price index."""
    if not window["rows"]:
        return dict(errors=errors, points=[], columns=[])
    start, end = window["rows"][0][0], window["rows"][-1][0]
    anchor = base["index"]
    inputs = [("標的", base)]
    if base["bench"] and base["asset"]["symbol"] != anchor["symbol"]:
        inputs.append(("大盤", dict(asset=anchor, rows=base["bench"], source=base["benchRef"])))
    elif base["asset"]["symbol"] != anchor["symbol"]:
        errors.append("缺少大盤行情")
    inputs.extend(selected)
    extra = base.get("inputs", {})
    currency = "TWD" if base["asset"]["market"] == "TW" else "USD"
    if extra.get("return_currency") != currency or (extra.get("date") or "") > end:
        extra = {}
    sector = extra.get("sector_index")
    if sector and not any(role == "產業指數" for role, _ in selected):
        inputs.append(("產業指數", dict(asset=dict(type="指數", symbol="SECTOR", name=sector["name"]),
                       rows=[dict(date=k, close=v) for k, v in sector["close"].items()], source=extra["evidence"])))
    columns, values = [], []
    seen = set()
    for role, item in inputs:
        asset = item["asset"]
        if asset["symbol"] in seen:
            continue
        seen.add(asset["symbol"])
        rows = {r["date"]: r for r in item["rows"] if start <= r["date"] <= end}
        if not rows:
            errors.append(asset["name"]+" 沒有重疊日期")
            continue
        meta = dict(role=role, name=asset["name"], symbol=asset["symbol"], type=asset["type"],
                    source=reference(item["source"]))
        if role == "比較標的" and item["end"] == base["end"] == end and asset["type"] == "股票":
            meta["values"] = {k: item["multiples"].get(k, {}).get("current") for k in ("pe", "pb")}
        columns.append(meta)
        values.append(rows)
    dates = sorted(set.intersection(*(set(v) for v in values)))
    if len(dates) < 2:
        errors.append("共同交易日不足兩日，無法比較")
        dates = []
    levels = [extra.get("return_levels", {}).get(c["symbol"], {}) for c in columns]
    total = bool(dates) and all(positive(v.get(d)) for d in dates for v in levels)
    approx = all(c["type"] != "指數" for c in columns)
    field = "total_return" if total else "adjusted" if approx else "close"
    if field == "close":
        for _, item in inputs:
            if any(a.get("kind") == "splits" and start < a["date"] <= end for a in item["source"].get("actions", [])):
                errors.append("期間含分割，無法確認整組價格可比，暫停比較")
                dates = []
                break
    if total:
        points = [[d, *[100*v[d]/v[dates[0]] for v in levels]] for d in dates]
        for col in columns:
            col["source"] = reference(extra.get("evidence", {}))
    else:
        points = [[d, *[100*v[d][field]/v[dates[0]][field] for v in values]] for d in dates]
    return dict(columns=columns, points=points, basis=field, errors=errors,
                currency=currency,
                partial=bool(dates and (dates[0] != start or dates[-1] != end or len(dates) < len(window["rows"]))))
