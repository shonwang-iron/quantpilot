"""Ordered research report and chart data for the offline dashboard."""

import math
from datetime import date

from .ai import SECTIONS
from .quality import assess
from .intelligence import signals, source_tier
from .sampling import basis, ranked_events
from .analysis import (LABELS, WEIGHTS, financials, historical_scenarios, prepare_events,
                       scores, sentiment, technical, valuation_stress)

METRICS = {
    "revenue": "營收", "revenue_ytd": "累計營收", "monthly_revenue": "月營收",
    "monthly_revenue_yoy": "月營收年增率", "net_income": "淨利",
    "net_income_ytd": "累計歸母淨利", "gross_profit": "毛利",
    "gross_profit_ytd": "累計毛利", "operating_income": "營業利益",
    "operating_income_ytd": "累計營業利益", "eps": "EPS", "eps_ytd": "累計 EPS",
    "gross_margin": "毛利率", "operating_margin": "營業利益率",
    "operating_cash_flow": "營業現金流", "capex": "資本支出",
    "free_cash_flow": "自由現金流", "assets": "資產", "liabilities": "負債",
    "equity": "權益", "parent_equity": "歸母權益", "roe_annualized": "期末權益年化 ROE 估算",
    "liabilities_ratio": "負債占資產", "pe": "本益比",
    "pb": "股價淨值比", "dividend_yield": "殖利率",
}


def fmt(value, unit=""):
    if value is None:
        return "未取得"
    if isinstance(value, (int, float)):
        return ("{:,.2f}".format(value).rstrip("0").rstrip(".") or "0") + unit
    return str(value)


def para(text, kind="AI 分析推論"):
    return {"type": "text", "kind": kind, "text": str(text)}


def table(headers, rows):
    return {"type": "table", "headers": list(headers), "rows": [[str(x) for x in r] for r in rows]}


def evidence_link(e):
    return e.get("url") or "未提供連結"


def finite(value):
    return isinstance(value, (float, int)) and math.isfinite(value)


def ai_scenarios(ai, price):
    grouped = {}
    for row in (ai or {}).get("scenarios", []):
        m = row["months"]
        lo, hi = row["low_return"], row["high_return"]
        if (m in (1, 3, 6, 12, 36) and finite(lo) and finite(hi) and -100 <= lo <= hi
                and row.get("assumptions") and row.get("rationale")):
            grouped.setdefault(m, {})[row["case"]] = dict(row,
                low_price=price*(1+lo/100), high_price=price*(1+hi/100))
    result = []
    for m, cases in sorted(grouped.items()):
        if set(cases) != {"Bear", "Base", "Bull"}:
            continue
        weights = [c["weight"] for c in cases.values()]
        if not all(finite(w) and 0 <= w <= 100 for w in weights) or abs(sum(weights)-100) > .1:
            for c in cases.values():
                c["weight"] = None
        result.append({"months": m, "method": "AI 引用資料下的情境假設",
                       "bands": [cases[k] for k in ("Bear", "Base", "Bull")]})
    return result


def summarize_changes(previous, current):
    if not previous:
        return ["首次研究，沒有前次結果可比較。"]
    changes = []
    for label, key in (("最新股價", "price"), ("30 日情緒指數", "mood30"),
                       ("完整研究評分", "score"), ("本益比", "pe")):
        a, b = previous.get(key), current.get(key)
        if a != b:
            changes.append(label + "由 " + fmt(a) + " 變為 " + fmt(b))
    old, new = previous.get("facts", {}), current.get("facts", {})
    for key in sorted(set(old) | set(new)):
        if old.get(key) != new.get(key):
            changes.append(key + " 由 " + fmt(old.get(key)) + " 變為 " + fmt(new.get(key)))
    if previous.get("thesis") != current.get("thesis"):
        changes.append("研究論點草案已變更，正式論點狀態請見第 16 節。")
    for key, label in (("trends", "產業趨勢"), ("scenarios", "情境區間")):
        old, new = previous.get(key, {}), current.get(key, {})
        for item in sorted(set(old) | set(new)):
            if old.get(item) != new.get(item):
                changes.append(label + " " + item + " 由 " + str(old.get(item, "未評估")) +
                               " 變為 " + str(new.get(item, "未評估")))
    new_events = set(current.get("event_titles", [])) - set(previous.get("event_titles", []))
    if new_events:
        changes.append("新增事件 " + "、".join(sorted(new_events)[:10]))
    return changes or ["可比較的數值與論點草案未見變化。"]


def build(asset, data, ai, errors, previous=None, state=None):
    state = state or {}
    today = date.today()
    prices, benchmark, quality = assess(asset, data, errors, today)
    price, price_date = quality["price"], quality["date"]
    usable = not quality["blocks"]
    tech = technical(prices, benchmark) if usable else {}
    fin = financials(data.get("facts", []), price if usable else None)
    ai = ai or {}
    ai_events = []
    for e in ai.get("events", []):
        from .ai import official_domain
        row = dict(e, official=official_domain(e["url"]) and e["kind"] == "官方重大公告",
                   event_date=e.get("event_date") or None)
        if row.get("kind") in ("投資社群討論", "尚未證實的市場傳聞"):
            row["official"] = False
        ai_events.append(row)
    events = prepare_events(data.get("events", []), ai_events, asset)
    mood = sentiment(events, today)
    mood["signals"] = signals(events, prices if usable else [], today)
    score_inputs = ai if usable else dict(ai, scores=[r for r in ai.get("scores", [])
                                                    if r["category"] not in ("technical", "valuation")])
    rating = scores(fin, tech, mood, score_inputs, asset["type"] == "ETF")
    hist = historical_scenarios(prices) if usable else []
    pe = (fin["latest"].get("pe") or fin["derived"].get("pe") or {}).get("value")
    scenarios = ai_scenarios(ai, price) if usable and price else []
    if not scenarios and usable and quality["pe_ok"] and price and asset["type"] != "ETF":
        scenarios = valuation_stress(price, pe)
    if not scenarios:
        scenarios = hist
    if price:
        for group in scenarios:
            for band in group["bands"]:
                band.setdefault("low_price", price * (1 + band["low_return"] / 100))
                band.setdefault("high_price", price * (1 + band["high_return"] / 100))
    snapshot = {"date": today.isoformat(), "price": price, "price_date": price_date,
                "mood30": mood["windows"]["30"]["index"],
                "score": rating["total"], "pe": pe, "thesis": ai.get("thesis") or None,
                "facts": {METRICS.get(k, k) + "（" + str(v["period"]) + "）": v["value"]
                          for k, v in fin["latest"].items()},
                "trends": {r["name"]: r["direction"] for r in ai.get("trends", [])},
                "scenarios": {str(g["months"]) + " 月 " + b["case"]:
                              [round(b["low_return"], 2), round(b["high_return"], 2)]
                              for g in scenarios for b in g["bands"]},
                "event_titles": [e["title"] for e in events if e.get("level") in ("L2", "L3")]}
    changes = summarize_changes(previous, snapshot)
    sections = [{"title": title, "blocks": []} for title in SECTIONS]
    def add(n, *blocks):
        sections[n-1]["blocks"].extend(blocks)
    add(1, para(asset["name"] + "（" + asset["symbol"] + "）" + asset["type"] +
                "研究，資料截至 " + today.isoformat() + "。", "已確認的事實"),
        para("市場狀態 " + tech.get("state", "未評估") + "。研究評分 " + rating["label"] + "。"))
    add(2, table(("價格", "日期", "幣別", "市場狀態"),
                 [(fmt(price), price_date or "未取得", asset["currency"], tech.get("state", "未評估"))]))
    add(2, para(quality["reason"], "行情基準"))
    if quality["intraday"]:
        live = quality["intraday"]
        add(2, para(f"{live['date']} {live['price']} {asset['currency']}，不參與估值", "盤中參考"))
    if quality["retry"]:
        add(1, para("僅重取 " + quality["retry"]["name"] + "，其餘公開資料沿用舊快照，未重新執行 AI。", "部分更新"))
    for warning in quality["warnings"]:
        add(2, para(warning, "資料限制"))
    if not usable:
        add(1, para("暫停技術、價格衍生估值與情境計算。" + "；".join(quality["blocks"]), "資料限制"))
    add(18, table(("資料健康中心", "狀態", "最近資料期", "影響", "原因"),
                  [(s["name"], s["status"], s["date"] or "未知", s["impact"], s["detail"] or "—")
                   for s in quality["sources"]]))
    if data.get("institutions"):
        inst = data["institutions"]
        add(2, table(("三大法人", "買賣超股數", "日期"),
                     [(k, fmt(v), inst["date"]) for k, v in inst["net_shares"].items()]),
            para(evidence_link(inst["evidence"]), "資料來源"))
    add(3, para(rating["label"] + "。評估權重涵蓋率 " + str(rating["coverage"]) + "%。"
                + ("完整總分 " + fmt(rating["total"]) if rating["total"] is not None else
                   "已評項目加權得分 " + fmt(rating["weighted_points"]) + "，其餘未評估。")),
        table(("項目", "權重", "分數", "依據"),
              [(LABELS[k], str(WEIGHTS[k])+"%", fmt(v["score"]), v["rationale"])
               for k, v in rating["items"].items()]),
        para("評分代表研究條件，無法視為上漲機率或交易訊號。"))
    recent = ranked_events(events, today)
    if recent:
        add(4, table(("發布／事件日", "類型／來源", "摘要", "方向／程度", "可信度／期限", "反映股價", "等級", "連結"),
            [((e.get("published") or "未知") + "／" + (e.get("event_date") or "未知"),
              e.get("kind", "") + "／" + (e.get("source") or "未知") + " · " + e["tier"], e.get("summary") or e["title"],
              e["sentiment"] + "／" + str(e["impact"]) + " · " + e["method"], (str(e.get("confidence") or
              ("官方來源" if e.get("official") else "待核實")) + "／" +
              e.get("horizon", "待評估")),
              e.get("priced_in", "未知"), e.get("level", "L1"),
              " ".join(x["url"] for x in e["reports"] if x.get("url"))) for e in recent[:100]]))
        add(4, para("S 官方公告、A 政府統計、B 媒體或法人觀點、C 社群、D 傳聞。來源分級不代表事件已證實。", "研究方法"))
    else:
        add(4, para("近期事件資料不足。"))
    add(5, table(("期間", "樣本數", "指數", "狀態", "樣本可信度", "正向", "中性", "負向"),
                 [(d+" 日", w["count"], fmt(w["index"]), w["label"], w["reliability"],
                   *[w["counts"][k] for k in ("正向", "中性", "負向")])
                  for d, w in mood["windows"].items()]),
        para(mood["method"], "研究方法"),
        para("新聞與社群有選樣偏差，標題詞典可能誤判。情緒無法直接預測股價。"))
    add(5, table(("期間", "事件發布範圍", "報導數", "事件數", "有效率", "最大來源／占有效樣本", "官方來源", "社群／傳聞"),
                 [(d + " 日", (v["first"]+" 至 "+v["last"]) if v["first"] else "無",
                   v["reports"], v["count"], fmt(w["effective_pct"], "%"),
                   (w["top_source"] or "—") + "／" + fmt(w["concentration"], "%"),
                   v["official"], v["unconfirmed"]) for d, v in mood["heat"].items()
                  for w in [mood["windows"][d]]]),
        table(("期間", "資訊類型", "有效樣本", "指數"), [(d+" 日", name, c["count"], fmt(c["index"]))
              for d, w in mood["windows"].items() for name, c in w["channels"].items()]),
        *[para(s, "近兩週觀察") for s in mood["signals"]],
        table(("近 30 日主題類型", "數量"), mood["topics"].items()))
    if asset["type"] == "ETF":
        fund = data.get("fund", {})
        add(6, para("ETF 追蹤指數 " + str(fund.get("index") or "未取得") +
                    "，類型 " + str(fund.get("type") or "未取得") + "。", "已確認的事實"),
            para("揭露持股 " + fmt(fund.get("count")) + " 檔，前五大權重 " +
                 fmt(fund.get("top5_weight"), "%") + "。", "已確認的事實"))
        if fund.get("holdings"):
            add(6, table(("成分", "代號", "權重", "產業"),
                         [(r["name"], r["symbol"], fmt(r["weight"], "%"), r.get("sector") or "未取得")
                          for r in fund["holdings"][:30]]))
        if fund.get("sectors"):
            add(6, para("產業權重依可取得的持股彙整，揭露權重合計 " + fmt(fund.get("disclosed_weight"), "%") + "。"),
                table(("產業", "已揭露權重"), [(k, fmt(v, "%")) for k, v in
                                                  sorted(fund["sectors"].items(), key=lambda x: -x[1])]))
        if fund.get("flow"):
            flow = fund["flow"]
            add(6, table(("項目", "數值"), [("流通單位", fmt(flow["outstanding_units"])),
                ("單位淨變化", fmt(flow["net_unit_change"])), ("每單位淨值", fmt(flow["nav"])),
                ("申贖金額粗估", fmt(flow["estimated_flow"], asset["currency"]))]),
                para("申贖粗估為單位變化乘以淨值，需留意分割及資料日期。" + evidence_link(flow["evidence"])))
        if ai.get("fund_details"):
            add(6, table(("基金項目", "資料", "期間", "來源"),
                [(r["name"], r["value"], r["period"], " ".join(r["urls"])) for r in ai["fund_details"]]))
        add(6, para("費用、資金流及追蹤誤差須依發行商揭露或下方引用資料確認。"))
    else:
        all_fin = {**fin["latest"], **fin["derived"], **fin["comparisons"]}
        if all_fin:
            add(6, table(("指標", "數值", "期間", "來源"),
                [(METRICS.get(k, k.replace("_yoy", " 同期變動")), fmt(v["value"], v["unit"]),
                  v.get("period") or "未知", evidence_link(v.get("evidence", {})))
                 for k, v in all_fin.items()]))
        else:
            add(6, para("尚無可用的財務數值。"))
        hist_rows = [r for r in data.get("facts", []) if r.get("value") is not None]
        if len(hist_rows) > len(fin["latest"]):
            add(6, table(("歷史指標", "期間", "口徑", "數值", "來源"),
                [(METRICS.get(r["metric"], r["metric"]), r["period"], basis(r), fmt(r["value"], r["unit"]),
                  evidence_link(r["evidence"])) for r in hist_rows]))
    if ai.get("trends"):
        add(7, table(("趨勢", "方向", "程度", "時間", "可能性", "價格反映", "論點影響", "來源"),
            [(r["name"], r["direction"], fmt(r["impact"]), r["timing"], r["likelihood"],
              r["priced_in"], r["thesis_effect"], " ".join(r["urls"])) for r in ai["trends"]]))
    if ai.get("chain"):
        add(8, table(("角色", "企業／環節", "關係", "來源"),
                    [(r["role"], r["name"], r["relation"], " ".join(r["urls"])) for r in ai["chain"]]))
    if ai.get("competitors"):
        add(9, table(("企業", "指標", "數值", "期間", "來源"),
                    [(r["name"], r["metric"], fmt(r["value"], r["unit"]), r["period"],
                      " ".join(r["urls"])) for r in ai["competitors"]]))
    if tech:
        add(10, table(("指標", "數值"), [
            *[("MA" + k, fmt(v)) for k, v in tech["averages"].items()],
            ("RSI 14", fmt(tech["rsi14"])), ("MACD", fmt(tech["macd"])),
            ("訊號線", fmt(tech["macd_signal"])), ("柱狀值", fmt(tech["macd_histogram"])),
            ("布林通道", str(tech["bollinger20"] or "未取得")),
            ("支撐參考", fmt(tech["support"])), ("壓力參考", fmt(tech["resistance"])),
            ("年化波動率", fmt(tech["annualized_volatility_pct"], "%")),
            ("歷史最大回撤", fmt(tech["max_drawdown_pct"], "%")),
            ("成交量", fmt(tech["volume"])), ("20 日均量", fmt(tech["volume_mean20"])),
            ("相對大盤報酬", str(tech["relative_return_pct"]))]),
            para("均線及技術指標採供應商還原價，支撐壓力採近 60 日價格分位數。"
                 "交易所備援日線未還原時，分割與除息可能扭曲指標。", "研究方法"))
    if scenarios:
        for group in scenarios:
            add(11, para(str(group["months"]) + " 個月，" + group["method"], "未來情境預測"),
                table(("情境", "價格區間", "報酬區間", "假設", "權重", "觸發／風險"),
                [(b["case"], (fmt(b.get("low_price")) + "～" + fmt(b.get("high_price"))),
                  fmt(b["low_return"], "%") + "～" + fmt(b["high_return"], "%"),
                  b.get("assumptions", "歷史分位數，假設分布延續"),
                  fmt(b.get("weight"), "%"), (b.get("triggers", "") + " " + b.get("risks", "")).strip())
                 for b in group["bands"]]))
    else:
        add(11, para("價格或估值資料不足，無法建立有依據的價格情境。"))
    if hist:
        add(11, table(("期間月", "重疊樣本", "樣本外起點數", "中位預測 MAE", "10–90 分位覆蓋率"),
            [(g["months"], g["samples"], g["validation"]["origins"],
              fmt(g["validation"]["mae_pct"], " 個百分點"),
              fmt(g["validation"]["coverage"] * 100 if g["validation"]["coverage"] is not None else None, "%"))
             for g in hist]))
    add(11, para("歷史分位帶包含重疊樣本，誤差可能低估。EPS／本益比壓力測試使用固定假設，"
                 "情境區間並非信賴區間，權重未知時不配置。歷史報酬無法保證未來。", "研究方法"))
    add(14, para("僅列已找到公告來源的未來事件。"))
    if ai.get("calendar"):
        add(14, table(("事件", "日期", "來源"),
                      [(r["name"], r["date"], " ".join(r["urls"])) for r in ai["calendar"]]))
    if data.get("macro"):
        add(15, table(("總體參考", "數值", "日期", "來源"),
            [(k, fmt(v["value"], v["unit"]) + ("，年增 " + fmt(v["yoy"], "%") if "yoy" in v else ""),
              v["date"], evidence_link(v["evidence"])) for k, v in data["macro"].items()]),
            para("美國總體資料作為全球環境參考，對個股的影響需另行分析。"))
    add(16, para(state.get("formal_thesis") or "尚未建立正式投資論點。", "正式投資論點"))
    if ai.get("thesis"):
        add(16, para(ai["thesis"], "待審核論點"))
    for text in ai.get("invalidation", []):
        add(16, para(text, "論點失效條件"))
    if state.get("pending"):
        p = state["pending"]
        add(16, para("待確認代碼 " + p["id"] + "。狀態 " + p["status"] + "。"))
    add(17, *[para(c, "前次比較") for c in changes])
    sources = list(data.get("sources", [])) + [r["evidence"] for r in data.get("facts", [])]
    if data.get("institutions"):
        sources.append(data["institutions"]["evidence"])
    if data.get("fund", {}).get("flow"):
        sources.append(data["fund"]["flow"]["evidence"])
    if data.get("fund", {}).get("holdings_evidence"):
        sources.append(data["fund"]["holdings_evidence"])
    sources += [r["evidence"] for r in data.get("macro", {}).values()]
    sources += ai.get("sources", [])
    sources += [e for e in events if e.get("url")]
    sources += [r for e in events for r in e["reports"] if r.get("url")]
    unique = {}
    for source in sources:
        if source.get("url"):
            unique.setdefault(source["url"], source)
    add(18, table(("來源", "發布日", "事件日", "官方", "來源分級", "連結"),
                  [(s.get("source", ""), s.get("published") or "未知", s.get("event_date") or "未知",
                    "是" if s.get("official") else "待核實", s.get("tier") or source_tier(s), url)
                   for url, s in unique.items()]))
    for error in errors:
        add(18, para(error, "資料限制"))
    add(18, para("搜尋結果與社群樣本不完整。AI 引用仍需核對原文，缺少資料的指標保留未評估。"
                 "資料更新時間與事件日期可能不同。", "資料限制"))
    for sec in ai.get("sections", []):
        if not usable and sec["section"] in (10, 11):
            continue
        for claim in sec["claims"]:
            add(sec["section"], para(claim["text"] + "\n來源 " + " ".join(claim["urls"]),
                                      claim["classification"] + "（AI 引用）"))
    for section in sections:
        if not section["blocks"]:
            section["blocks"].append(para("資料不足，尚未完成有來源的評估。", "資料限制"))
    charts = chart_data(asset, data, ai, tech, mood, scenarios, events, state.get("history", []), price)
    return {"asset": asset, "date": today.isoformat(), "quality": quality, "sections": sections, "charts": charts,
            "snapshot": snapshot, "rating": rating, "sentiment": mood, "scenarios": scenarios,
            "events": events, "changes": changes, "errors": errors}


def chart_data(asset, data, ai, tech, mood, scenarios, events, history, price):
    currency = asset["currency"]
    stamp = date.today().isoformat()
    source = "資料截至 " + stamp + "；來源詳見報告第 18 節"
    charts = []
    def chart(title, kind, payload, note):
        charts.append({"title": title, "kind": kind, "data": payload, "note": source + "；" + note})
    def line(name, points):
        return {"name": name, "points": [{"x": str(x), "y": y} for x, y in points
                                          if y is not None and math.isfinite(y)]}
    series = tech.get("series", [])
    chart("歷史股價走勢", "line",
          [line("還原收盤價", [(r["date"], r["close"]) for r in series]),
           line("20 日均線", [(r["date"], r["ma20"]) for r in series])], currency + "；還原價")
    forecast = [{"months": g["months"], "case": b["case"], "low": b.get("low_price"),
                 "high": b.get("high_price")} for g in scenarios for b in g["bands"]
                if b.get("low_price") is not None]
    chart("未來股價三情境", "forecast", forecast, currency + "；情境假設")
    chart("股價預測不確定性區間", "band", forecast,
          currency + "；情境上下界，非統計信賴區間")
    facts = data.get("facts", [])
    financial_series = []
    for metric in ("revenue", "revenue_ytd", "eps", "eps_ytd", "monthly_revenue"):
        series_by_basis = {}
        for row in facts:
            if row["metric"] == metric and row.get("value") is not None:
                series_by_basis.setdefault((basis(row), row["unit"]), []).append(row)
        for (kind, unit), rows in series_by_basis.items():
            rows.sort(key=lambda r: r["period"])
            if len(rows) > 1 and rows[0]["value"]:
                base = rows[0]["value"]
                financial_series.append(line(f"{METRICS.get(metric, metric)}（{kind}，{unit}）",
                                             [(r["period"], 100*r["value"]/base) for r in rows]))
    chart("營收及 EPS 成長趨勢", "line", financial_series, "各序列首期設為 100；期間口徑見財務表")
    pe_values = {r["date"]: r["pe"] for r in history if r.get("pe") is not None}
    for r in facts:
        if r["metric"] == "pe" and r.get("period") and r.get("value") is not None:
            pe_values[r["period"]] = r["value"]
    pe = sorted(pe_values.items())
    chart("歷史本益比及估值區間", "line",
          [line("本益比", pe)] if pe else [],
          "倍；由本地研究快照累積")
    chart("產業成長趨勢", "list",
          [{"title": r["name"], "detail": "方向 " + r["direction"] + "；時間 " + r["timing"] +
            "；可能性 " + r["likelihood"], "urls": r["urls"]} for r in ai.get("trends", [])],
          "產業研究推論")
    chart("產業上下游供應鏈關聯", "chain", {"center": asset["name"], "nodes": ai.get("chain", [])},
          "關係須查閱引用來源")
    window = mood["windows"]["30"]
    chart("正向、中性、負向情緒占比", "bar",
          [{"title": k, "value": v} for k, v in window["counts"].items()] if window["count"] else [],
          "近 30 日去重樣本數 " + str(window["count"]) + "，" + window["reliability"])
    mood_by_day = {r["date"]: r["index"] for r in mood["daily"] if r["index"] is not None}
    price_by_day = {r["date"]: r["close"] for r in series}
    matching = sorted(set(mood_by_day) & set(price_by_day))
    base = price_by_day[matching[0]] if matching else None
    chart("市場情緒與股價對照", "line", [
          line("情緒指數", [(d, mood_by_day[d]) for d in matching]),
          line("股價變化 %", [(d, (price_by_day[d]/base-1)*100) for d in matching])],
          "每日有效樣本不足 5 筆不顯示，情緒為 -100～100，股價為相對首日變化百分比")
    chart("新聞事件與股價時間軸", "timeline",
          [{"title": e["title"], "date": e.get("event_date") or e.get("published"),
            "detail": "參考股價 " + fmt(price_by_day.get(e.get("event_date") or e.get("published"))),
            "urls": [e["url"]]}
           for e in events if (e.get("event_date") or e.get("published")) in price_by_day][:30],
          currency + "；事件日缺漏時使用發布日")
    comp = ai.get("competitors", [])
    chart("個股與競爭對手比較", "compare",
          [{"title": r["name"], "metric": r["metric"], "value": r["value"], "unit": r["unit"],
            "period": r["period"], "urls": r["urls"]} for r in comp if finite(r.get("value"))],
          "僅比較相同指標、單位與期間")
    chart("投資風險雷達", "radar",
          [{"title": r["name"], "value": r["score"]} for r in ai.get("risks", [])
           if r["score"] is not None and 1 <= r["score"] <= 5], "研究推論，1～5 分")
    chart("未來重大事件時間軸", "timeline",
          [{"title": r["name"], "date": r["date"], "urls": r["urls"]}
           for r in ai.get("calendar", []) if r.get("date", "") >= stamp], "已公告日期")
    return charts
