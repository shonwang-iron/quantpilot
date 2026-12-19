"""Dated share flows, balances and fund snapshots. Never forward-fill missing dates."""
import os
import re
from collections import defaultdict
from datetime import date, timedelta
from math import isfinite
from urllib.parse import urlencode

from . import etf, providers
from .quality import day, positive

TOTAL = "三大法人買賣超股數"
FOREIGN = "外陸資買賣超股數(不含外資自營商)"
TRUST = "投信買賣超股數"
DEALER = "自營商買賣超股數"
DATASETS = {"法人歷史": "TaiwanStockInstitutionalInvestorsBuySell",
            "外資持股": "TaiwanStockShareholding", "融資融券": "TaiwanStockMarginPurchaseShortSale",
            "大戶持股": "TaiwanStockHoldingSharesPer"}


def numeric(v):
    return type(v) in (int, float) and isfinite(v)


def net_by_group(rows):
    values = {}
    for r in rows:
        name = r.get("name")
        buy, sell = providers.number(r.get("buy")), providers.number(r.get("sell"))
        if name in values:
            return {}
        if buy is not None and sell is not None and min(buy, sell) >= 0:
            values[name] = buy-sell
    result = {FOREIGN: values.get("Foreign_Investor"), TRUST: values.get("Investment_Trust")}
    # Foreign dealer trades are already included in dealer activity.
    if "Dealer_self" in values and "Dealer_Hedging" in values:
        result[DEALER] = values["Dealer_self"] + values["Dealer_Hedging"]
    elif "Dealer" in values and not {"Dealer_self", "Dealer_Hedging"}.intersection(values):
        result[DEALER] = values["Dealer"]
    if len(result) == 3 and all(numeric(v) for v in result.values()):
        result[TOTAL] = sum(result.values())
    return {k: v for k, v in result.items() if v is not None}


def parse(label, group):
    if label == "法人歷史":
        return net_by_group(group)
    if label == "大戶持股":
        # Use only the open-ended top tier, not totals or similarly named lower tiers.
        candidates = [providers.number(r.get("percent")) for r in group
                      if re.fullmatch(r"(?:1000001(?:以上|~|-|\+)?|>1000000)",
                                      str(r.get("HoldingSharesLevel")).replace(",", "").strip())]
        if len(candidates) == 1 and candidates[0] is not None and 0 <= candidates[0] <= 100:
            return {"large": candidates[0]}
        return {}
    if len(group) != 1:
        return {}
    fields = ({"foreign": "ForeignInvestmentSharesRatio"} if label == "外資持股" else
              {"margin": "MarginPurchaseTodayBalance", "short": "ShortSaleTodayBalance"})
    values = {k: providers.number(group[0].get(v)) for k, v in fields.items()}
    return {k: v for k, v in values.items() if v is not None and v >= 0 and (k != "foreign" or v <= 100)}


def fetch(client, symbol, label, end):
    start = (date.fromisoformat(end)-timedelta(days=89)).isoformat()
    url = "https://api.finmindtrade.com/api/v4/data?" + urlencode(
        dict(dataset=DATASETS[label], data_id=symbol, start_date=start, end_date=end))
    raw = client.json(url, finmind=True, limit=5000000)
    groups = defaultdict(list)
    if isinstance(raw, dict) and isinstance(raw.get("data"), list):
        for r in raw["data"]:
            if not isinstance(r, dict) or r.get("stock_id") != symbol:
                continue
            stamp = day(r.get("date"))
            if stamp and start <= stamp <= end:
                groups[stamp].append(r)
    points = {d: values for d, group in sorted(groups.items()) if (values := parse(label, group))}
    if not points:
        raise ValueError("未取得可核對的觀測值，請確認資料涵蓋及權限")
    ref = providers.evidence(label, url, "FinMind", event_date=max(points), kind="籌碼")
    return dict(points=points, evidence=ref)


def collect(client, asset, data, end):
    if not day(end):
        return
    data["capital"] = {}
    for label in DATASETS:
        if label == "大戶持股" and not os.environ.get("FINMIND_TOKEN"):
            continue
        series = client.attempt(label, lambda: fetch(client, asset["symbol"], label, end))
        if series:
            data["capital"][label] = series
            data["sources"].append(series["evidence"])


def institutions(data, history, cutoff):
    from .industry import flow_history
    info = data.get("capital", {}).get("法人歷史", {})
    dated = [dict(flow=dict(date=d, net_shares=v, evidence=info["evidence"]))
             for d, v in info.get("points", {}).items()]
    # Keep exchange publications in preference to computed totals on overlapping dates.
    return flow_history(dated + list(history), data.get("institutions"), cutoff)


def fund_snapshot(data, cutoff):
    fund = data.get("fund", {})
    result = {}
    hold = fund.get("holdings_evidence", {})
    weights = etf.exposures(fund)
    total = sum(weights.values())
    if total and day(hold.get("published")) and hold["published"] <= cutoff:
        complete = 99 <= total <= 101 and all(
            r.get("symbol") and positive(r.get("weight")) for r in fund.get("holdings", []))
        result["positions"] = dict(date=hold["published"], coverage=total,
            top=sum(sorted(weights.values(), reverse=True)[:10]),
            hhi=sum((w/total)**2 for w in weights.values()) if complete else None, ref=hold)
    flow = fund.get("flow", {})
    source = flow.get("evidence", {})
    stamp = day(source.get("published"))
    if stamp and stamp <= cutoff:
        nav, units = flow.get("nav"), flow.get("outstanding_units")
        result["fund"] = dict(date=stamp, nav=nav, units=flow.get("net_unit_change"),
            assets=nav*units if positive(nav) and positive(units) else None,
            amount=flow.get("estimated_flow"), ref=source)
    return result


def fund_history(history, current):
    result = {}
    for kind in ("positions", "fund"):
        dated = {}
        for s in [*history, {"fund_stats": current}]:
            point = s.get("fund_stats", {}).get(kind)
            if point:
                dated[point["date"]] = point
        result[kind] = [dated[d] for d in sorted(dated)[-365:]]
    return result


def windows(rows, flows, funds, extra, cutoff):
    result = {}
    records = {r["date"]: r for r in flows}
    balances = defaultdict(dict)
    for key, series in extra.items():
        if key != "法人歷史":
            for stamp, obs in series["points"].items():
                balances[stamp].update(obs)
    activity = {r["date"]: r for r in funds}
    for period in (7, 30, 90):
        start = (date.fromisoformat(cutoff)-timedelta(days=period-1)).isoformat()
        days = []
        for row in rows:
            stamp = row["date"]
            if not start <= stamp <= cutoff:
                continue
            entry = records.get(stamp, {})
            fund = activity.get(stamp, {})
            vals = entry.get("net_shares", {})
            days.append(dict(date=stamp, price=row["adjusted"], volume=row.get("volume"),
                             foreignNet=vals.get(FOREIGN), trust=vals.get(TRUST), dealer=vals.get(DEALER),
                             total=vals.get(TOTAL), units=fund.get("units"), amount=fund.get("amount"),
                             ref=entry.get("evidence")))
        summary = {}
        for key in ("total", "foreignNet", "trust", "dealer", "units", "amount"):
            running = count = 0
            for r in days:
                value = r[key]
                if numeric(value):
                    running += value
                    count += 1
                    r[key+"Sum"] = running
            summary[key] = dict(count=count, sum=running if count else None)
        result[str(period)] = dict(start=start, end=cutoff, days=days, summary=summary,
            partial=not rows or rows[0]["date"] > start or rows[-1]["date"] < cutoff,
            balances=[dict(date=d, **balances[d]) for d in sorted(balances) if start <= d <= cutoff])
    return result
