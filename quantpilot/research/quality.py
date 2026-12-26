"""Point-in-time checks. Keep the source payload intact for audit and retries."""

from datetime import date
import math
import os

from . import issuers, sessions

CAPITAL = {"institution_history": "法人歷史", "foreign_ownership": "外資持股",
           "margin": "融資融券", "large_ownership": "大戶持股"}

# Name, affected analysis, matching collector diagnostics.
SOURCES = {
    **{key: ("FinMind "+label, "籌碼與量價", (label,)) for key, label in CAPITAL.items()},
    "profile": ("發行商基金概況", "ETF 費率與指數", ("元大基金概況", "iShares 基金概況")),
    "multiples": ("FinMind 歷史估值", "估值百分位", ("歷史估值",)),
    "monthly": ("FinMind 歷史月營收", "月營收趨勢", ("歷史月營收",)),
    "history": ("歷史日線", "技術、情境", ("歷史價格", "交易所歷史價格", "台股月線")),
    "quote": ("交易所收盤", "報價、估值", ("交易所最新價格",)),
    "institutions": ("三大法人", "法人動向", ("三大法人",)),
    "tw": ("交易所財務", "財務、估值", ("台股財務", "台股估值", "台股月營收", "台股損益表", "台股資產負債表")),
    "finmind": ("FinMind", "歷年財報", ("台股歷史",)),
    "sec": ("SEC 財報", "財務、估值", ("SEC 財報",)),
    "filings": ("SEC 公告", "重大事件", ("SEC 公告",)),
    "news": ("Google News", "新聞、情緒", ("新聞搜尋",)),
    "reddit": ("Reddit", "社群情緒", ("Reddit 公開討論",)),
    "benchmark": ("市場指數", "相對報酬", ("大盤比較",)),
    "macro": ("FRED", "總體環境", ("美國總體經濟資料",)),
    "holdings": ("發行商持股", "ETF 集中度", ("元大官方持股", "State Street 官方持股", "iShares 官方持股", "發行商持股", "持股產業分類")),
    "flow": ("元大申贖", "ETF 資金流", ("元大基金申贖",)),
}


def available(asset):
    if asset["type"] == "指數":
        from .instruments import benchmark
        other = asset["symbol"] != benchmark(asset)["symbol"]
        return ["history", "news", "reddit", "macro"] + (["benchmark"] if other else [])
    tw = asset["market"] == "TW"
    etf = asset["type"] == "ETF"
    keys = ["history"]
    if tw:
        keys += ["quote", "institutions", *CAPITAL]
        if not etf:
            keys += ["tw", "finmind", "multiples", "monthly"]
    elif not etf:
        keys += ["sec", "filings"]
    adapter = (issuers.identify(asset) or {}).get("adapter") if etf else None
    if adapter:
        keys.append("holdings")
    if adapter in ("yuanta", "ishares"):
        keys.append("profile")
    if adapter == "yuanta":
        keys.append("flow")
    return keys + ["news", "reddit", "benchmark", "macro"]


def event_provider(row):
    if row.get("source") == "SEC EDGAR" and row.get("official"):
        return "filings"
    return "reddit" if row.get("kind") == "投資社群討論" else "news"


def fact_provider(row):
    name = row.get("evidence", {}).get("source", "")
    return "sec" if name == "SEC EDGAR" else "finmind" if name.startswith("FinMind") else "tw"


def day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        return None


def positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def clean(rows, today):
    by_day, problems = {}, set()
    for row in rows:
        stamp = day(row.get("date"))
        if not stamp or stamp > today or not all(positive(row.get(k)) for k in ("close", "adjusted")):
            problems.add("日線日期或價格無效")
        elif stamp in by_day and any(by_day[stamp][k] != row[k] for k in ("close", "adjusted")):
            problems.add("同日有矛盾日線")
        else:
            by_day[stamp] = row
    return [by_day[k] for k in sorted(by_day)], sorted(problems)


# Keep the legacy block strings readable in archived snapshots. A raw-close
# disagreement also invalidates adjusted forecasts (they use a raw anchor).
CONFLICT = "同日未還原收盤價相差超過 0.5%"
UNADJUSTED = "日線缺少還原價，無法排除除息或分割影響"
JUMP = "相鄰還原價變動超過 50%，需核對"


def price_issues(obj):
    """Locate quality blocks on the original input, including pre-quality packets."""
    data, cutoff = obj["data"], obj["cutoff"]
    blocks = set(obj.get("qualityBlocks") or [])
    issues = []

    def add(reason, stamp=None, basis="both", previous=None):
        issues.append(dict(reason=reason, date=stamp, basis=basis, previous=previous))

    quote = data.get("quote") or {}
    official = day(quote.get("date"))
    if not blocks and not official:
        return []
    rows = {}
    for row in data.get("prices", []):
        stamp = day(row.get("date"))
        if not stamp or stamp > cutoff:
            continue
        if stamp == official and positive(quote.get("price")) and positive(row.get("close")):
            if abs(row["close"]/quote["price"]-1) > .005:
                add(CONFLICT, stamp)
        if not blocks:
            continue
        if "日線日期或價格無效" in blocks:
            if not positive(row.get("close")):
                add("日線日期或價格無效", stamp)
            elif not positive(row.get("adjusted")):
                add("日線日期或價格無效", stamp, "adjusted")
        if "同日有矛盾日線" in blocks and stamp in rows:
            for k in ("close", "adjusted"):
                if rows[stamp].get(k) != row.get(k):
                    add("同日有矛盾日線", stamp, "both" if k == "close" else k)
                    break
        if UNADJUSTED in blocks and row.get("unadjusted"):
            add(UNADJUSTED, stamp, "adjusted")
        rows[stamp] = row
    if JUMP in blocks:
        dates = sorted(d for d, row in rows.items() if positive(row.get("adjusted")))
        for a, b in zip(dates, dates[1:]):
            if abs(rows[b]["adjusted"]/rows[a]["adjusted"]-1) > .5:
                add(JUMP, b, "adjusted", a)
    if "近期日線缺漏，暫停計算" in blocks:
        for gap in (data.get("alignment") or {}).get("gaps") or []:
            if day(gap):
                add("近期日線缺漏，暫停計算", day(gap))
    # A source-wide disclaimer covers every day even when some rows have flags.
    if UNADJUSTED in blocks and any(s.get("kind") == "價格" and "未還原" in s.get("title", "")
                                     for s in data.get("sources", [])):
        add(UNADJUSTED, basis="adjusted")
    for reason in sorted(blocks - {i["reason"] for i in issues}):
        if reason in (UNADJUSTED, JUMP):
            add(reason, basis="adjusted")
        elif reason == CONFLICT or reason.startswith(("官方收盤日", "行情逾", "日線末日")):
            add(reason, official if reason == CONFLICT and official else cutoff)
        else:
            add(reason)  # Unknown legacy blocks must not silently pass.
    return issues


def price_block(obj, basis, start=None, end=None):
    issues = obj.get("qualityIssues")
    if issues is None:
        issues = price_issues(obj)
    reasons = []
    for issue in issues:
        if issue["basis"] not in ("both", basis):
            continue
        stamp = issue["date"]
        if stamp and ((start and (issue["previous"] or stamp) < start) or (end and stamp > end)):
            continue
        reasons.append((stamp+" " if stamp else "") + issue["reason"])
    if not reasons:
        return ""
    label = "還原報酬" if basis == "adjusted" else "未還原收盤"
    return label + "行情需核對，" + "、".join(dict.fromkeys(reasons))


def assess(asset, data, errors=(), today=None):
    today = today or date.today()
    rows, blocks = clean(data.get("prices", []), today.isoformat())
    bench, bench_errors = clean(data.get("benchmark", []), today.isoformat())
    quote = data.get("quote") or {}
    warnings = []
    end = rows[-1]["date"] if rows else None
    official = day(quote.get("date"))
    if quote and (not official or official > today.isoformat() or not positive(quote.get("price"))):
        warnings.append("交易所報價無效，已排除")
        official = None
    if official:
        reason = "採交易所已公布收盤價"
        price = quote["price"]
        if end and end != official:
            warnings.append(f"交易所 {official}、日線 {end}，日期不同")
        rows = [r for r in rows if r["date"] <= official]
        if not rows or rows[-1]["date"] != official:
            blocks.append("官方收盤日缺少對應日線")
        elif abs(rows[-1]["close"] / price - 1) > .005:
            blocks.append(CONFLICT)
        elif end != official:
            reason += "，截去較新的未核對日線"
    else:
        price = rows[-1]["close"] if rows else None
        reason = "採最後一筆可用日線收盤價" if rows else "缺少有效收盤價"
        if asset["market"] == "TW" and asset["type"] != "指數" and rows:
            warnings.append("無交易所收盤可交叉核對")
    stamp = official or end
    calendar = sessions.audit(rows, asset["market"])
    if calendar["closed"]:
        warnings.append(f"含 {calendar['closed']} 筆休市日行情，連續報酬已在該處中斷。")
    if calendar["endStatus"] in ("未知", "休市"):
        blocks.append("日線末日非已核對開市日，暫停計算")
    if calendar["count"]:
        warnings.append(f"日線缺少 {calendar['count']} 個預期交易日，可能停牌或來源缺漏。日報酬不跨缺口。")
    if not calendar["supported"]:
        warnings.append("超出內建交易日曆年份，未知日期不列為缺日或連續報酬。")
    from . import availability, coverage
    known, audit = availability.select(data, stamp or today.isoformat(), asset["market"])
    excluded = audit["total"]-len(known)
    if excluded:
        warnings.append(f"{excluded} 筆財務資料未採用，詳見財務時點核對。")
    alignment = data.get("alignment") or {}
    if any(r.get("adjustment_basis") == "unit_factor" for r in rows):
        warnings.append("交易所補取開高低收，前後日還原因子均為 1 且未見除息或分割，補取日還原價按因子 1 推算。")
    if alignment.get("gaps") and alignment.get("status") == "補取失敗" and not blocks:
        blocks.append("近期日線缺漏，暫停計算")
    if not stamp:
        blocks.append("無有效行情")
    elif ((today - date.fromisoformat(stamp)).days > 7
          and next(sessions.missing(stamp, today.isoformat(), asset["market"]), None)):
        blocks.append("行情逾 7 個日曆日，請查核休市、停牌或來源延遲")
    if not rows:
        blocks.append("缺少可用日線")
    if any(r.get("unadjusted") for r in rows) or any(
            "未還原" in s.get("title", "") for s in data.get("sources", []) if s.get("kind") == "價格"):
        blocks.append(UNADJUSTED)
    if any(abs(b["adjusted"]/a["adjusted"] - 1) > .5 for a, b in zip(rows, rows[1:])):
        blocks.append(JUMP)
    if bench_errors or any(r.get("unadjusted") for r in bench):
        warnings.append("大盤日線異常，略過相對報酬")
        bench = []
    if data.get("intraday"):
        warnings.append("盤中報價僅供參考，未納入收盤計算")
    pe_dates = [r.get("period") for r in known if r["metric"] == "pe"]
    pe_ok = not pe_dates or stamp in pe_dates
    if not pe_ok:
        warnings.append("本益比與收盤日不同，停用該估值假設")
    health = source_health(asset, data, errors, end, official, bench_errors)
    if asset["type"] == "ETF" and data.get("fund", {}).get("holdings"):
        from . import holdings
        disclosure = holdings.check(asset, data["fund"], stamp or today.isoformat())
        for item in health:
            if item["id"] == "holdings" and not disclosure["complete"]:
                notes = [item.get("detail"), disclosure["reason"] or "未揭露部位不補值"]
                item.update(status=disclosure["use"], detail="。".join(filter(None, notes)))
    if end and (blocks or calendar["count"] or calendar["closed"] or not calendar["supported"] or (official and official != end)) and health[0]["status"] == "已取得":
        health[0]["status"] = "需核對"
    if quote and not official:
        for item in health:
            if item["id"] == "quote":
                item["status"] = "異常"
    access = coverage.matrix(asset, data, stamp or today.isoformat(), errors)
    check = dict(access=access, date=stamp, price=price, reason=reason, historyDate=end, quoteDate=official,
                 alignedDate=rows[-1]["date"] if rows else None, alignment=data.get("alignment"),
                 calendar=calendar, factAudit=audit, excludedFacts=excluded, warnings=warnings, blocks=blocks, sources=health, pe_ok=pe_ok,
                 intraday=data.get("intraday"), retry=data.get("retry"))
    return rows, bench, check


def source_health(asset, data, errors, end, official, bench_errors):
    fund = data.get("fund") or {}
    dates = {"history": [end] if end else [], "quote": [official] if official else [],
             "multiples": [r["date"] for r in data.get("multiples", [])],
             "monthly": [r["period"] for r in data.get("monthly", [])],
             "profile": [fund["profile"]["evidence"].get("published")] if fund.get("profile") else [],
             "institutions": [(data.get("institutions") or {}).get("date")] if (
                 data.get("institutions") or {}).get("net_shares") else [],
             "benchmark": [x.get("date") for x in data.get("benchmark", [])],
             "macro": [x.get("date") for x in data.get("macro", {}).values()],
             "holdings": [(fund.get("holdings_evidence") or {}).get("published")] if fund.get("holdings") else [],
             "flow": [fund["flow"].get("evidence", {}).get("published")] if fund.get("flow") else []}
    for key, label in CAPITAL.items():
        dates[key] = list(data.get("capital", {}).get(label, {}).get("points", {}))
    for row in data.get("events", []):
        dates.setdefault(event_provider(row), []).append(row.get("published"))
    for row in data.get("facts", []):
        dates.setdefault(fact_provider(row), []).append(row.get("period"))
    result = []
    for key in available(asset):
        name, impact, prefixes = SOURCES[key]
        values = dates.get(key, [])
        latest = max(filter(None, values), default=None)
        issues = [err for err in errors if err.startswith(prefixes)]
        if key == "large_ownership" and not values and not issues:
            result.append(dict(id=key, name=name, status="需權限", date=None, impact=impact,
                               detail="需有資料權限的 FINMIND_TOKEN，也可補充本機資料。", retry=False))
            continue
        if key == "benchmark":
            issues += bench_errors
        if key == "institutions" and latest and latest != official:
            issues.append("與收盤日不同")
        if key == "flow" and values and fund["flow"].get("estimated_flow") is None:
            issues.append("缺少淨值或單位變化")
        if key == "history" and data.get("sources"):
            name = next((s["source"] for s in data["sources"] if s.get("kind") == "價格"
                         and "日線" in s.get("title", "") and (s.get("series") == "history" or
                         "%5E" not in s.get("url", "").upper())), name)
        if key == "history":
            name = "歷史日線 · " + name if name != "歷史日線" else name
        status = ("部分異常" if values else "失敗") if issues else (
            "已取得" if latest else "日期未知" if values else "缺資料")
        result.append(dict(id=key, name=name, status=status, date=latest, impact=impact,
                           detail="；".join(issues)[:400], retry=True))
    if asset["type"] == "ETF" and "holdings" not in available(asset):
        ref = fund.get("holdings_evidence") or {}
        result.append(dict(id="holdings", name="發行商持股", status="本機補充" if ref.get("supplemental") else "尚未支援",
                           date=ref.get("published"), impact="ETF 集中度", detail="本基金尚未接入自動持股來源", retry=False))
    for row in result:
        needs_key = row["id"] in ("sec", "filings") and not os.getenv("SEC_USER_AGENT")
        row["mode"] = ("需權限" if needs_key or row["status"] == "需權限" else
                       "需補充" if not row["retry"] else "自動可取")
    return result
