"""Preview one historical gap and re-check exactly the approved observation on apply."""
import json
import math
from datetime import date

from ..quant import catalog
from . import market, providers, quality, refresh, sessions, simulation


def sample(rows, region):
    tail = simulation.sample(rows, region)
    return dict(count=len(tail), start=tail[0]["date"] if tail else None,
                minimum=simulation.MIN_BARS, short=max(0, simulation.MIN_BARS-len(tail)))


def details(asset, data, rows):
    region = asset["market"]
    key = region+"-"+asset["symbol"]
    source = market.evidence(data)
    actions = catalog.events(key, source)
    gaps = []
    for left, right in zip(rows, rows[1:]):
        days = list(sessions.missing(left["date"], right["date"], region))
        for day in days:
            gaps.append(dict(date=day, left=left["date"], right=right["date"],
                             before=catalog.factor(left), after=catalog.factor(right),
                             single=len(days) == 1))
    return dict(sample=sample(rows, region), gaps=gaps[::-1], actions=actions[::-1],
                source=source.get("source"), url=source.get("url"), obtained=source.get("obtained"),
                covered=isinstance(source.get("actions"), list), repair=data.get("repair"))


def eligible(asset, rows, source, target):
    region = asset["market"]
    if (not quality.day(target) or not sessions.verified(target, region)
            or any(r["date"] == target for r in rows)):
        raise ValueError("請指定缺漏的已知開市日")
    left = next((r for r in reversed(rows) if r["date"] < target), None)
    right = next((r for r in rows if r["date"] > target), None)
    point = {"date": target}
    if not (left and right and sessions.continuous(left, point, region)
            and sessions.continuous(point, right, region)):
        raise ValueError("僅可補取兩側都有相鄰開市日的單日缺口")
    if not isinstance(source.get("actions"), list) or any(
            not quality.day(a.get("date")) or left["date"] < a["date"] <= right["date"]
            for a in source["actions"]):
        raise ValueError("公司行動紀錄不完整或跨越除息、分割事件")
    a, b = catalog.factor(left), catalog.factor(right)
    if not a or not b or not math.isclose(a, b, rel_tol=1e-5):
        raise ValueError("缺口兩側還原因子缺失或變動，無法核對")
    return left, right


def validate(bar):
    if (not all(quality.positive(bar.get(k)) for k in ("open", "high", "low", "close", "volume"))
            or not bar["low"] <= min(bar["open"], bar["close"]) <= max(bar["open"], bar["close"]) <= bar["high"]):
        raise ValueError("補取日開高低收或成交量無效")


def candidate(asset, client, rows, source, target):
    left, right = eligible(asset, rows, source, target)
    tw = asset["market"] == "TW" and asset["type"] != "指數"
    if tw and catalog.factor(left) == catalog.factor(right) == 1 and target in source.get("missing", []):
        bar, ref = providers.exchange_bar(asset, client, rows, source, target, {})
        validate(bar)
        return bar, [ref]

    # Never multiply the exchange close by an interpolated factor.
    fresh, ref = providers.yahoo_prices(dict(asset), client, retry=True)
    window = [r for r in fresh if left["date"] <= r["date"] <= right["date"]]
    if [r["date"] for r in window] != [left["date"], target, right["date"]]:
        raise ValueError("重取後缺少目標日或相鄰日還原價")
    bar = window[1]
    validate(bar)
    if (not isinstance(ref.get("actions"), list) or any(
            left["date"] < a["date"] <= right["date"] for a in ref["actions"])
            or any(not catalog.factor(r) or not math.isclose(catalog.factor(r), catalog.factor(left), rel_tol=1e-5)
                   for r in window)
            or any(not math.isclose(old["close"], new["close"], rel_tol=1e-6)
                   for old, new in ((left, window[0]), (right, window[2])))):
        raise ValueError("新版還原因子、公司行動或相鄰收盤價不符")
    evidence = [dict(ref, title="補取還原日線", series="backfill", event_date=target,
                     actions=[], missing=[])]
    if tw:
        raw, exchange = providers.tw_history(asset, client, months=1, asof=date.fromisoformat(target))
        official = next((r for r in raw if r["date"] == target), {})
        validate(official)
        if not all(math.isclose(bar[k], official[k], rel_tol=1e-5) for k in ("open", "high", "low", "close")):
            raise ValueError("與交易所開高低收不符")
        evidence.append(dict(exchange, title="交易所補取核對", series="backfill", event_date=target))
        bar = dict(bar, volume=official["volume"])
    return dict(bar, adjustment_basis="matched_provider", source=ref["url"]), evidence


def preview(report, target, client):
    asset, data = report["asset"], report["research"]["data"]
    rows, _, check = quality.assess(asset, data, today=date.fromisoformat(report["date"]))
    region = asset["market"]
    before = sample(rows, region)
    result = dict(date=target, before=before, ready=False)
    try:
        if check["blocks"]:
            raise ValueError("請先處理來源異常。" + "、".join(check["blocks"]))
        bar, refs = candidate(asset, client, rows, market.evidence(data), target)
        new = sorted(rows+[bar], key=lambda r: r["date"])
        _, _, after = quality.assess(asset, dict(data, prices=new), today=date.fromisoformat(report["date"]))
        if after["blocks"] or after["calendar"]["count"] != check["calendar"]["count"]-1:
            raise ValueError("補取後未通過行情品質檢查")
        result.update(ready=True, bar=bar, factor=catalog.factor(bar), after=sample(new, region),
                      oldGaps=check["calendar"]["count"], newGaps=after["calendar"]["count"],
                      sources=[dict(source=r["source"], url=r["url"], official=r.get("official")) for r in refs])
        result["approval"] = catalog.digest([sessions.VERSION, asset, data, result])
        return result, refs
    except (KeyError, IndexError, TypeError, OSError, ValueError) as exc:
        result["reason"] = str(exc) or "來源暫時無法核對"
        return result, []


def inspect(root, request):
    key, stamp, target = (request.get(k) for k in ("key", "stamp", "date"))
    if not all(isinstance(v, str) for v in (key, stamp, target)):
        raise ValueError("缺少標的、快照或日期")
    if quality.day(target) != target:
        raise ValueError("日期應為 YYYY-MM-DD")
    path = refresh.snapshot_path(root, key, stamp)
    report = json.loads(path.read_text(encoding="utf-8"))
    asset = report["asset"]
    if key != asset["market"]+"-"+asset["symbol"] or not report.get("research", {}).get("data"):
        raise ValueError("快照與指定標的不符或缺少來源資料")
    return preview(report, target, providers.Client(approval=providers.policy.Approval(True)))[0]


def apply(report, target, approval, client, stamp):
    result, refs = preview(report, target, client)
    if not result["ready"] or result["approval"] != approval:
        raise ValueError(result.get("reason") or "資料已變更，請重新預覽")
    data = report["research"]["data"]
    data["prices"] = sorted(data["prices"]+[result["bar"]], key=lambda r: r["date"])
    data["sources"].extend(refs)
    data["repair"] = dict(result, parent=stamp)
