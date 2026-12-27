"""Read-only observations for the desktop data health planner. No provider calls."""
from collections import defaultdict
from datetime import date, timedelta

from . import availability, event_stream, holdings, industry, market, quality, sessions

# Each cell stores a state, a human explanation and a comparable observation.
# Only common, observed dates are comparable across two research snapshots.
OK, GAP, OLD, CONFLICT = "完整", "缺漏", "過期", "衝突"
UNKNOWN, CLOSED, HALT, NA = "未核實", "休市", "停牌", "不適用"
EMPTY, UNSAMPLED = "已查無事件", "未取樣"
KINDS = {
    "prices": ("日線", "交易所日線、還原行情檔", "行情回測、技術指標與情境模擬"),
    "actions": ("公司行動", "公司公告、除權息與拆併股清單", "股息再投入、含息報酬與交割"),
    "facts": ("財報", "公開資訊觀測站、SEC EDGAR 或財務匯入檔", "基本面成長、估值及多因子策略"),
    "etf": ("ETF 持股", "發行商持股揭露檔", "持股穿透、集中度及風險評估"),
    "industry": ("產業", "產業研究補充檔", "景氣循環、產業趨勢與情緒策略"),
    "news": ("新聞", "新聞匯入檔與查詢紀錄", "市場情緒、熱度基線及事件研究"),
}


def days(start, end):
    first, last = map(date.fromisoformat, (start, end))
    for i in range((last-first).days+1):
        yield (first+timedelta(days=i)).isoformat()


def day_of(value, region):
    local = sessions.local_clock(value, region)
    return local.date().isoformat() if local else quality.day(value)


def bar_value(row):
    return tuple(row.get(k) for k in ("open", "high", "low", "close", "volume", "adjusted", "halted"))


def price_index(obj):
    rows, problems = {}, {}
    for row in obj["data"].get("prices", []):
        stamp = quality.day(row.get("date"))
        if not stamp:
            continue
        if stamp > obj["cutoff"]:
            problems[stamp] = UNKNOWN, "已有日線，晚於已核對的行情基準日"
        if stamp in rows and bar_value(rows[stamp]) != bar_value(row):
            problems[stamp] = CONFLICT, "同日有不同日線"
        rows[stamp] = row
    for issue in quality.price_issues(obj):
        reason = issue["reason"]
        if issue["date"] and issue["date"] in rows:
            state = CONFLICT if "矛盾" in reason or reason == quality.CONFLICT else UNKNOWN
            if reason.startswith("行情逾"):
                state = OLD
            problems.setdefault(issue["date"], (state, reason))
    return rows, problems


def price_cell(stamp, region, index, now):
    rows, problems = index
    row = rows.get(stamp)
    status = sessions.status(date.fromisoformat(stamp), region)
    if status == "未知":
        return UNKNOWN, "日曆未涵蓋", None
    if status == "休市":
        return (CONFLICT, "休市日有日線", None) if row else (CLOSED, "交易所休市", None)
    if sessions.boundary(stamp, region) > now:
        return UNKNOWN, "尚未收盤", None
    if row is None:
        return GAP, "開市日缺日線，請先核對上市與停牌紀錄", None
    value = bar_value(row)
    if stamp in problems:
        return (*problems[stamp], value)
    if row.get("halted") is True:
        return HALT, "日線明列停牌", value
    o, h, low, close, volume, adjusted, _ = value
    if not all(map(quality.positive, (o, h, low, close, volume, adjusted))) or row.get("unadjusted"):
        return UNKNOWN, "請核對開高低收、成交量與還原價", value
    if not low <= min(o, close) <= max(o, close) <= h:
        return CONFLICT, "開高低收矛盾", value
    return OK, status, value


def coverage(data, kind):
    """Explicit sampling or disclosure metadata only. An empty event list proves nothing."""
    meta = (data.get("coverage") or {}).get(kind, {})
    return meta if isinstance(meta, dict) else {}


def event_cells(obj, kind, start, end):
    data, region, cutoff = obj["data"], obj["asset"]["market"], obj["cutoff"]
    actions = kind == "actions"
    ref = market.evidence(data)
    records = ref.get("actions") if actions else event_stream.headlines(data)
    grouped = defaultdict(list)
    for row in records or []:
        stamp = quality.day(row.get("date")) if actions else day_of(row.get("published_at") or row.get("published"), region)
        if stamp and stamp <= cutoff:
            grouped[stamp].append(row)
    meta = coverage(data, kind)
    sampled = set(meta.get("sampled", [])) if actions else event_stream.sampled(data)
    if actions and isinstance(records, list):
        # A history adapter's event list covers its observed sessions, not a gap in that series.
        sampled.update(r["date"] for r in data.get("prices", []) if quality.day(r.get("date")))
    cells = {}
    for stamp in days(start, end):
        rows = grouped.get(stamp, [])
        if rows:
            if actions:
                values = sorted(str((a.get("kind"), a.get("value"), a.get("payment_date"))) for a in rows)
                if any(a.get("kind")=="dividends" and not quality.day(a.get("payment_date")) for a in rows):
                    cells[stamp] = GAP, "股息缺入帳日", values
                    continue
            else:
                values = sorted({(str(r.get("url") or ""), str(r.get("title") or "")) for r in rows})
            cells[stamp] = OK, f"有 {len(values)} 筆紀錄", values
        elif actions and sessions.status(date.fromisoformat(stamp),region)=="休市":
            cells[stamp] = CLOSED, "休市，未列事件", None
        elif stamp <= cutoff and stamp in sampled:
            cells[stamp] = EMPTY, "已查詢，來源未列事件", []
        else:
            cells[stamp] = UNSAMPLED, "未見當日查詢紀錄", None
    return cells


def disclosure_cells(obj, start, end):
    data, cutoff = obj["data"], obj["cutoff"]
    fund = data.get("fund", {})
    ref = fund.get("holdings_evidence") or {}
    stamp = quality.day(ref.get("event_date") or ref.get("published"))
    dates = coverage(data, "etf").get("disclosures", [])
    cells = {d:(GAP, "缺指定揭露日的持股", None) for d in dates
             if quality.day(d) and start <= d <= min(end, cutoff)}
    for point in data.get("etf_history", []):
        d = point["date"]
        if start <= d <= min(end, cutoff) and isinstance(point["ref"], holdings.ReviewedDisclosure):
            state = (OLD if d < min(end, cutoff) else OK) if point["complete"] else UNKNOWN
            note = point["reason"] or f"未識別權重 {point['unknown']:.2f}%"
            cells[d] = state, "本機核對 · "+note, None
    if stamp and start <= stamp <= min(end, cutoff):
        audit = holdings.check(obj["asset"], fund, stamp)
        state = OK if audit["complete"] else UNKNOWN
        if "重複" in audit["reason"] or "超過" in audit["reason"]:
            state = CONFLICT
        if state == OK and stamp < min(end, cutoff):
            state = OLD
        values = sorted(str((r.get("symbol"), r.get("weight"))) for r in fund.get("holdings", []))
        if audit["weights"] or stamp not in cells or cells[stamp][0] == GAP:
            cells[stamp] = state, audit["reason"] or ("非期末揭露" if state==OLD else audit["use"]), values
    return cells


def quarter_cells(obj, kind, start, end):
    data, region = obj["data"], obj["asset"]["market"]
    cutoff = min(end, obj["cutoff"])
    actual, issues = defaultdict(list), {}
    if kind == "facts":
        rows = data.get("facts", []) + (data.get("signals") or {}).get("facts", [])
        _, selection = availability.select(dict(facts=rows), cutoff, region)
        for row, reason in zip(rows, selection["reasons"]):
            period = availability.period_end(row.get("period"))
            if not period or not start <= period <= cutoff or row.get("metric") in ("pe","pb","yield"):
                continue
            if row.get("metric") not in ("revenue","net_income","eps","operating_margin","operating_cash_flow"):
                continue
            if reason == "採用":
                actual[period].append((row["metric"], row["value"], row.get("unit"), row.get("start")))
            elif "矛盾" in reason:
                issues[period] = CONFLICT, reason, None
            elif reason not in ("舊版修訂", "重複"):
                issues.setdefault(period, (UNKNOWN, reason, None))
    else:
        rows = [row for key in ("industry","signals","event_batches") for row in (data.get(key) or {}).get("series", [])]
        for row in industry.available_series(rows, cutoff, region):
            if start <= row["period"] <= cutoff:
                actual[row["period"]].append(("產業營收年增率", row["value"], "%"))
    cells = {}
    for period, values in actual.items():
        names = {r[0] for r in values}
        fields = dict(revenue="營收", net_income="淨利", operating_margin="營業利益率", operating_cash_flow="營業現金流")
        missing = [label for name,label in fields.items() if name not in names] if kind=="facts" else []
        state = GAP if missing else OK
        desc = "成長策略缺"+"、".join(missing) if missing else f"已核對 {len(values)} 項"
        if kind=="facts" and not missing:
            single = {m for m,_,_,s in values if quality.day(s) and
                      75 <= (date.fromisoformat(period)-date.fromisoformat(s)).days <= 105}
            if not set(fields).issubset(single):
                state, desc = UNKNOWN, "需核對單季起訖日，累計值不能視為單季"
        cells[period] = state, desc, sorted(values, key=str)
    cells.update({d:v for d,v in issues.items() if d not in cells or v[0]==CONFLICT})
    # A supplied fiscal schedule takes precedence over any inferred calendar quarters.
    due = coverage(data, kind).get("due", {})
    if due:
        for period, deadline in due.items():
            if quality.day(period) and start <= period <= cutoff and quality.day(deadline) and deadline <= cutoff:
                cells.setdefault(period, (GAP, f"應公布日 {deadline}，缺期別", None))
    else:
        for year in range(int(start[:4]), int(cutoff[:4])+1):
            for q in range(1, 5):
                period = availability.period_end(f"{year}-Q{q}")
                if not start <= period <= cutoff:
                    continue
                if not any(d[:4]==period[:4] and (int(d[5:7])+2)//3==q for d in cells):
                    cells[period] = UNKNOWN, "未提供應公布日，僅列候查季度", None
    available = [d for d,c in cells.items() if c[0]==OK]
    if available:
        last = max(available)
        if cells[last][0]==OK and (date.fromisoformat(cutoff)-date.fromisoformat(last)).days>180:
            cells[last] = OLD, "最新季度距期末逾 180 天", cells[last][2]
    return cells


def observations(obj, kind, start, end, now, index):
    asset = obj["asset"]
    if ((kind in ("facts","industry") and asset["type"]!="股票") or
            (kind=="etf" and asset["type"]!="ETF")):
        return {start:(NA, "此標的不適用", None)}
    if kind=="prices":
        return {d:price_cell(d, asset["market"], index, now) for d in days(start, end)}
    # A dated disclosure can be newer than the last aligned quote.
    obj = dict(obj, cutoff=obj.get("asof", obj["cutoff"]))
    if kind in ("news","actions"):
        return event_cells(obj, kind, start, end)
    if kind=="etf":
        return disclosure_cells(obj, start, end)
    return quarter_cells(obj, kind, start, end)
