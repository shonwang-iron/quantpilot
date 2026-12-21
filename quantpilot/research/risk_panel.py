"""Snapshot-only diagnostics. Indicators have different units and are never summed."""
from datetime import date, timedelta
from math import isfinite, sqrt
from statistics import median, pstdev

from . import availability, event_stream, market, portfolio, sessions
from .quality import day, positive


def numeric(v):
    return type(v) in (int, float) and isfinite(v)


def reference(ref):
    return {k: ref[k] for k in ("source", "url", "published") if ref.get(k)}


def environment(macro, key, cutoff, fx):
    series = macro.get(key) or {}
    points = {}
    for pair in series.get("history") or []:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        d, v = pair
        if day(d) and d <= cutoff and numeric(v) and (not fx or v > 0):
            if d in points and points[d] != v:
                return None, d, "同日數值矛盾，請重取總體資料"
            points[d] = v
    stamps = sorted(points)[-22:]
    if len(stamps) < 22:
        return None, None, f"有效觀測 {len(stamps)}/22，請更新 FRED 總體資料"
    start, end = stamps[0], stamps[-1]
    dates = list(map(date.fromisoformat, stamps))
    span = (dates[-1]-dates[0]).days
    gap = max((b-a).days for a,b in zip(dates,dates[1:]))
    detail = f"{start} 起 22 筆，跨度 {span} 天、最大缺口 {gap} 天"
    if gap>10 or span>45:
        return None, end, detail+"，缺口過長，請補齊觀測"
    age = (date.fromisoformat(cutoff)-date.fromisoformat(end)).days
    if age > 10:
        return None, end, detail+f"，最新觀測已相隔 {age} 天，請更新 FRED"
    a, b = points[start], points[end]
    value = 100*(b/a-1) if fx else 100*(b-a)
    return value, end, detail+"，僅反映市場環境，可能含修訂"


def panel(asset, data, rows, model, events, cutoff, pe_ok=True):
    result = []
    stock, index = asset["type"] == "股票", asset["type"] == "指數"
    def add(kind, label, value, unit, stamp, note, ref=None, na=False):
        status = "不適用" if na else "可觀察" if numeric(value) else "資料不足"
        result.append(dict(kind=kind, label=label, value=value if numeric(value) else None,
                           status=status, unit=unit, date=stamp, note=note, ref=reference(ref or {})))

    stable = sessions.recent(rows, asset["market"]) if rows else []
    price_ref = market.evidence(data)
    n = min(60, max(0, len(stable)-1))
    end = stable[-1]["date"] if stable else None
    rets = portfolio.paired(stable[-61:], "close" if index else "adjusted", asset["market"])
    add("市場", "60 日年化波動", pstdev(rets.values())*sqrt(252) if n == 60 else None, "%", end,
        ("點位" if index else "還原價")+"日報酬標準差 × √252" if n == 60
        else f"連續報酬 {n}/60，請檢查日線缺口與行情品質", price_ref)
    trades = [r["volume"]*r["close"]/10000 for r in stable[-20:]
              if numeric(r.get("volume")) and r["volume"] >= 0]
    add("流動性", "20 日成交額中位估算", median(trades) if len(trades) == 20 and not index else None,
        " 萬 "+asset["currency"], end if not index else None,
        "指數本身無成交部位" if index else "收盤價 × 成交量，未計買賣價差" if len(trades) == 20
        else f"成交量 {len(trades)}/20，需補齊連續量價", price_ref, index)

    multiples = model.get("multiples") or {}
    allowed = ("pe", "pb") if pe_ok else ("pb",)
    key = next((k for k in allowed if positive(multiples.get(k, {}).get("current"))), allowed[0])
    bucket = multiples.get(key, {})
    value = bucket.get("current") if stock and end and positive(bucket.get("current")) else None
    rank = bucket.get("percentile")
    note = "需有同日正倍數或可用的近四季獲利" if pe_ok else "本益比與收盤日不同，亦無同日正 PB"
    if value is not None:
        note = f"歷史百分位 {rank:.1f}（{bucket.get('n', 0)} 個月）" if numeric(rank) else "未取得足夠歷史月份，無百分位"
    add("估值", key.upper()+" 倍數", value, " 倍", end if stock else None,
        note if stock else "不套用單一企業估值", {"source": "快照估值模型"}, not stock)

    facts = {}
    disputed = False
    if stock:
        eligible, audit = availability.select(data, cutoff, asset["market"])
        disputed = any(r.get("metric") in ("assets", "liabilities") and reason == "同時發布數值矛盾"
                       for r, reason in zip(data.get("facts", []), audit["reasons"]))
        for row in eligible:
            if row["metric"] in ("assets", "liabilities"):
                key = (row["period"], row["unit"], row.get("start"))
                facts.setdefault(key, {})[row["metric"]] = row
    period = max(facts, key=lambda k: k[0], default=None)
    balance = facts.get(period, {})
    assets = balance.get("assets", {}).get("value")
    debt = balance.get("liabilities", {})
    ok = not disputed and positive(assets) and numeric(debt.get("value")) and debt["value"] >= 0
    add("財務", "負債占資產", 100*debt["value"]/assets if ok else None, "%", period[0] if period else None,
        "同日發布的財報數值矛盾，請核對原文" if disputed else
        "總負債 ÷ 總資產，須依產業解讀" if ok else "需最新同財期、同單位且已發布的負債及資產" if stock
        else "不套用單一企業資產負債表", debt.get("evidence"), not stock)

    fund = data.get("fund") or {}
    weights, reason = portfolio.disclosed(asset, fund, cutoff) if asset["type"] == "ETF" else ({}, "")
    largest = max(weights, key=weights.get, default=None)
    add("集中", "最大已知持股", weights.get(largest), "%", cutoff if weights else None,
        f"{largest}，已辨識 {sum(weights.values()):.2f}%，未揭露部分不補值" if weights else
        reason or ("未提供指數成分權重" if index else "請在組合中查看單一部位權重"),
        fund.get("holdings_evidence"), stock)

    macro = data.get("macro") or {}
    for kind, series, label, unit in (("利率", "美國 10 年期公債殖利率", "美債 10 年期殖利率變化", " 基點"),
                                    ("匯率", "美元兌新台幣", "每美元新台幣報價變動", "%")):
        value, stamp, note = environment(macro, series, cutoff, kind == "匯率")
        add(kind, label, value, unit, stamp, note, macro.get(series, {}).get("evidence"))

    start = (date.fromisoformat(cutoff)-timedelta(days=89)).isoformat()
    sample = [e for e in events if e.get("relevant") and e.get("tier") != "D" and e.get("url")
              and day(e.get("published")) and start <= e["published"] <= cutoff
              and day(e.get("effective_session")) and e["effective_session"] <= cutoff]
    sample = list({e["url"]:e for e in sample}.values())
    policy = [e for e in sample if e.get("kind") == "政策與總體經濟"]
    add("政策", "90 日政策與總經事件占比", 100*len(policy)/len(sample) if len(sample) >= 5 else None,
        "%", cutoff, f"去重事件 {len(policy)}/{len(sample)}，僅代表關注度" if len(sample) >= 5
        else f"相關事件 {len(sample)}/5，請更新新聞並核對發布日期",
        {"source": "快照事件清單"})
    counts = {"政策":0, "總經":0, "未細分":0}
    for event in policy:
        name = event_stream.topic(event)
        counts[name if name in counts else "未細分"] += 1
    result[-1]["groups"] = counts
    result[-1]["note"] += "。"+"、".join(f"{k} {v} 筆" for k,v in counts.items())
    return result
