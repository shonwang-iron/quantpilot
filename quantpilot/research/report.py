"""Ordered research report and chart data for the offline dashboard."""

import math
from datetime import date

from . import availability, capital, holdings, lineage, digest, evaluation, scoring, sessions
from .quality import assess, day
from .intelligence import signals, source_tier
from .sampling import basis, ranked_events
from . import valuation, etf, forecast, portfolio, industry, schema, risk_panel
from .analysis import HORIZONS, financials, historical_scenarios, prepare_events, sentiment, technical

METRICS = {
    "cash": "現金及約當現金", "current_assets": "流動資產", "current_liabilities": "流動負債",
    "interest": "利息費用", "inventory": "存貨", "receivables": "應收帳款", "tax": "所得稅",
    "pretax": "稅前收益", "buybacks": "回購支出", "dividends": "現金股利總額", "da": "折舊攤銷",
    "short_debt": "流動有息負債", "long_debt": "非流動長期債務", "shares": "流通股數",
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
        if any(not (cases["Bear"][k] <= cases["Base"][k] <= cases["Bull"][k])
               for k in ("low_return", "high_return")):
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
        if key == "score" and previous.get("score_version", "legacy") != current.get("score_version", "legacy"):
            changes.append("評分版本不同，暫不計算總分差異。前次 " + previous.get("score_version", "legacy") +
                           " " + fmt(previous.get("score")) + "，本次 " + current.get("score_version", "legacy") +
                           " " + fmt(current.get("score")) + "。")
            continue
        a, b = previous.get(key), current.get(key)
        if a != b:
            changes.append(label + "由 " + fmt(a) + " 變為 " + fmt(b))
    old, new = previous.get("facts", {}), current.get("facts", {})
    for key in sorted(set(old) | set(new)):
        if old.get(key) != new.get(key):
            changes.append(key + " 由 " + fmt(old.get(key)) + " 變為 " + fmt(new.get(key)))
    if previous.get("thesis") != current.get("thesis"):
        changes.append("研究論點草案已變更，正式論點狀態請見投資論點章節。")
    for key, label in (("trends", "產業趨勢"), ("industry_state", "產業觀察"), ("scenarios", "情境區間")):
        old, new = previous.get(key, {}), current.get(key, {})
        for item in sorted(set(old) | set(new)):
            if old.get(item) != new.get(item):
                changes.append(label + " " + item + " 由 " + str(old.get(item, "未評估")) +
                               " 變為 " + str(new.get(item, "未評估")))
    new_events = set(current.get("event_titles", [])) - set(previous.get("event_titles", []))
    if new_events:
        changes.append("新增事件 " + "、".join(sorted(new_events)[:10]))
    return changes or ["可比較的數值與論點草案未見變化。"]


def performance_table(rows):
    def percentage(x):
        return fmt(x*100, "%") if x is not None else "—"
    return table(("模型", "月", "起點", "MAE", "RMSE", "方向一致", "區間覆蓋", "平均寬度", "零報酬 MAE", "零報酬 RMSE"),
                 [(r["method"]+" · "+r["version"]+" · "+("還原" if r["basis"] == "adjusted" else "收盤"), r["months"], r["origins"], fmt(r["mae_pct"]), fmt(r["rmse_pct"]),
                   percentage(r["direction"]), percentage(r["coverage"]), fmt(r["width_pct"]),
                   fmt(r["flat_mae_pct"]), fmt(r["flat_rmse_pct"])) for r in rows])


def add_model_sections(add, model, risk, performance, alternatives, data, currency):
    add(3, para(model["profile"] + "評分。各因子限制在 0～100，資料不足不補分。", "評分方法"))
    if model["profile"] not in ("ETF", "指數"):
        add(3, para("基本面採年增率＋50、三年成長率 × 2＋50、ROE × 3＋30。財務健康採權益比率、"
                    "現金轉換倍數 × 80、流動倍數 × 50、利息保障倍數 × 12.5。每類至少兩個有效因子才等權計分。"
                    "估值採 100 減歷史百分位。金融業僅採 PB 估值，不套用一般企業負債比。", "評分方法"))
    if model["metrics"]:
        add(6, table(("進階指標", "數值", "期間", "口徑"),
                     [(r["name"], fmt(r["value"], r["unit"]), r["period"] or "未知", r["method"])
                      for r in model["metrics"]]))
    if data.get("inputs"):
        add(6, para(str(data["inputs"]["date"])+" · "+data["inputs"]["url"], "外部補充資料，待核實"))
    if model["profile"] == "ETF":
        if not model["complete"]:
            add(6, para("未取得完整且有日期的持股，集中度與有效持股數未評估。", "資料限制"))
        profile = model.get("fund_profile", {})
        if profile:
            add(6, table(("發行商項目", "揭露內容"), [(name, profile.get(key) or "未取得")
                for name, key in (("經理費", "management"), ("保管費", "custody"), ("調整規則", "rules"))]))
        if not model["tracking"]:
            add(6, para("缺少同幣別、同日、同為含息的淨值與標的指數，無法計算追蹤誤差。", "資料限制"))
    if model.get("multiples"):
        add("valuation", table(("估值倍數", "目前", "歷史月數", "第 10／50／90 百分位", "目前百分位"),
            [(k.upper(), fmt(v["current"]), v["n"], "／".join(fmt(x) for x in v.get("quantiles", [])[::2]) or "不足",
              fmt(v.get("percentile"), "%")) for k, v in model["multiples"].items()]),
            para("比較基準採最近 60 個可得月份的最後觀察值，不含當月。至少 12 個月份才計算百分位。", "研究方法"))
        if not model.get("dcf"):
            add("valuation", para("缺少可用每股現金流、估值基準或屬金融業，未提供現金流折現。", "資料限制"))
    dcf = model.get("dcf")
    if dcf:
        add("valuation", para(f"每股現金流 {dcf['cash']:.2f} · {dcf['basis']}。前五年成長 {dcf['growth']}%，"
                     f"終值成長 {dcf['terminal']}%，折現率 {dcf['rate']}%。屬假設試算，非目標價。", "DCF 敏感度"),
            table(("折現率", "每股折現值 · "+currency),
                  [(fmt(r, "%"), fmt(valuation.discounted(dcf["cash"], dcf["growth"], r, dcf["terminal"])))
                   for r in (dcf["rate"]-1, dcf["rate"], dcf["rate"]+1) if 0 < r <= 100 and r > dcf["terminal"]]))
    if risk:
        add("risks", table(("下行風險", "數值"), [
            ("日報酬樣本", risk["n"]), ("單日歷史 VaR 95%", fmt(risk["var"], "%")),
            ("單日歷史 CVaR 95%", fmt(risk["cvar"], "%")), ("年化下行波動", fmt(risk["downside"], "%")),
            ("相對大盤 Beta", fmt(risk["beta"])), ("最大回撤起點／谷底", risk["peak"]+"／"+risk["trough"]),
            ("谷底至收復交易日", risk["recovery"] if risk["recovery"] is not None else "尚未收復")]),
            para("最近最多 756 筆還原日報酬，以第 5 百分位及以下均值取負號表示損失。"
                 "最大回撤採全部日線。Beta 僅用相同起迄日。", "研究方法"), topic="technical")
    if alternatives:
        add(11, table(("候選模型", "月", "報酬口徑", "中樞", "上下界", "假設"),
            [(g["method"], g["months"], "含還原效果" if g["basis"] == "adjusted" else "價格",
              fmt(g["center"], "%"), fmt(g["bands"][0]["low_return"], "%")+"～"+fmt(g["bands"][-1]["high_return"], "%"),
              g["bands"][1].get("assumptions", "歷史分位帶")) for g in alternatives]))
    add(11, para(f"實際預測追蹤中 {performance['pending']} 筆，排除 {performance['excluded']} 筆。"
                 "同一基準日、期間、口徑及模型版本保留首次觀察。每月採 21 個交易日。誤差、寬度單位為百分點。", "到期追蹤"))
    for label, key in (("追蹤中", "pendingReasons"), ("排除", "exclusions")):
        if performance[key]:
            add(11, table((label+"原因", "筆數"), list(performance[key].items())))
    if performance["stats"]:
        add(11, performance_table(performance["stats"]),
            table(("模型", "月", "研究日", "基準日", "到期日", "預估中樞", "實際報酬"),
                  [(r["method"], r["months"], r["issued"], r["origin"], r["maturity"],
                    fmt(r["center"], "%"), fmt(r["actual"], "%")) for r in performance["recent"]]))


def chart_context(data, ai, stamp, blocked=False):
    """Only cite explicitly sourced AI sections from the same snapshot."""
    sources = {}
    for topic, records in ((6, [r.get("evidence", {}) for r in data.get("facts", [])]),
                           (5, data.get("events", [])), (10, [r for r in data.get("sources", [])
                            if r.get("kind") == "價格" and r.get("series") != "benchmark"])):
        names = sorted({r["source"] for r in records if r.get("source")})
        if names:
            sources[str(topic)] = "、".join(names[:4]) + " · 原文見報告來源"
    claims = {}
    for section in (ai or {}).get("sections", []):
        n = section.get("section")
        if blocked and n in (10, 11):
            continue
        for claim in section.get("claims", []):
            if claim.get("urls") and claim.get("text"):
                claims[str(n)] = claim["text"][:450] + " · " + claim["urls"][0]
                break
    return dict(date=stamp, ai=claims, sources=sources)


def build(asset, data, ai, errors, previous=None, state=None, score_months=12):
    state = state or {}
    today = date.today()
    prices, benchmark, quality = assess(asset, data, errors, today)
    price, price_date = quality["price"], quality["date"]
    usable = not quality["blocks"]
    market = asset["market"]
    stable = sessions.recent(prices, market) if usable else []
    tech = technical(stable, sessions.recent(benchmark, market)) if stable else {}
    asof = price_date or today.isoformat()
    known = availability.known(data, asof, market)
    quality["factAudit"].update(lineage.audit_summary(asset, data, asof))
    original = data
    observations, changeset = availability.revisions(dict(data, prices=prices, facts=known), state.get("observations"), asof)
    quality["revisions"] = changeset
    if changeset["count"]:
        quality["warnings"].append(f"與前次共有資料相比有 {changeset['count']} 筆異動，需核對來源修訂或除權息調整。")
    data = dict(data, facts=known, components=holdings.components(asset, data, asof) if asset["type"] == "ETF" else [])
    fin = financials(known, price if usable else None)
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
    seen = (state.get("observations") or {}).get("seen", {})
    observations["seen"] = dict(seen)
    for event in events:
        key = event.get("url")
        if key:
            first = event.get("first_obtained") or seen.get(key) or event.get("obtained") or event.get("available_at")
            observations["seen"][key] = event["first_obtained"] = first
    for event in events:
        event["category"] = digest.category(event)
        event["signal_at"] = availability.available(event, market)
    timing = availability.windows(events, today.isoformat(), asof, market)
    mood = sentiment(events, today)
    eligible_events = [e for e in events if e.get("effective_session") and e["effective_session"] <= asof]
    score_mood = sentiment(eligible_events, date.fromisoformat(asof))
    mood["signals"] = signals(events, prices if usable else [], today)
    fund_mode = asset["type"] == "ETF"
    is_index = asset["type"] == "指數"
    valid_rows = prices if usable else []
    model = (schema.index_model() if is_index else
             etf.analyse(asset, data, stable, tech, price_date or today.isoformat()) if fund_mode
             else valuation.stock(asset, dict(data, facts=known), fin, quality, state.get("history", [])))
    hist = historical_scenarios(prices, market) if usable else []
    ai_groups = ai_scenarios(ai, price) if usable and price else []
    scenarios, alternatives = forecast.project(model, price, valid_rows, hist, ai_groups, data, market)
    ledger, performance = forecast.monitor(state.get("forecast_log", []), alternatives, valid_rows, today.isoformat(), market)
    risk = forecast.risk(valid_rows, benchmark, market)
    multiples = {k: v["current"] for k, v in model.get("multiples", {}).items()}
    pe = multiples.get("pe")
    sector = industry.analyse(asset, data, ai, asof)
    history = state.get("history", [])
    flows = capital.institutions(data, history, today.isoformat())
    fund_stats = capital.fund_snapshot(data, asof, asset) if fund_mode else {}
    fund_history = capital.fund_history(history, fund_stats) if fund_mode else {}
    if fund_mode:
        fund_history["positions"] = [r for r in fund_history.get("positions", []) if r.get("verified") and r["date"] <= asof]
    if is_index or asset["type"] not in ("股票", "ETF"):
        rating = schema.unrated()
        if not is_index:
            rating["label"] = "標的類型待確認"
    elif fund_mode:
        rating = etf.rating(model, score_mood, score_months)
    else:
        rating = scoring.stock(asset, model, tech, score_mood, sector, stable, flows, asof, score_months)
    rating["version"] = schema.score_version(asset, score_months)
    rating["evidence"] = (f"行情基準 {asof}。情緒計分限基準日可反應的事件。資料限制 {len(quality['blocks'])} 項，"
                          f"警示 {len(quality['warnings'])} 項。詳見來源核對，涵蓋率不衡量可信度。")
    if model["profile"] == "金融業":
        for key in ("gross_margin", "operating_margin", "liabilities_ratio", "free_cash_flow"):
            fin["derived"].pop(key, None)
        rating["version"] += "-finance"
    review = scoring.comparison(rating, previous, state.get("history", []))
    relations = {r["role"] + "／" + r["name"]: r["relation"] for r in sector["nodes"]}
    snapshot = {"date": today.isoformat(), "price": price, "earnings": model.get("earnings"), "price_date": price_date,
                "report_version": schema.REPORT_VERSION, "fund_stats": fund_stats, **scoring.summary(rating),
                "type": asset["type"], "currency": asset["currency"], "pb": multiples.get("pb"), "ps": multiples.get("ps"),
                "price_forecasts": {str(g["months"]): [[b["low_return"], b["high_return"]] for b in g["bands"]]
                                    for g in scenarios if g["basis"] == "close"},
                "mood30": mood["windows"]["30"]["index"],
                "pe": pe, "thesis": ai.get("thesis") or None,
                "facts": {METRICS.get(k, k) + "（" + str(v["period"]) + "）": v["value"]
                          for k, v in fin["latest"].items()},
                "trends": {r["name"]: r["direction"] for r in sector["impacts"]},
                "industry_state": {"週期": sector["cycle"], **relations},
                "flow": data.get("institutions"),
                "scenarios": {str(g["months"]) + " 月 " + b["case"]:
                              [round(b["low_return"], 2), round(b["high_return"], 2)]
                              for g in scenarios for b in g["bands"]},
                "event_titles": [e["title"] for e in events if e.get("level") in ("L2", "L3")]}
    changes = summarize_changes(previous, snapshot)
    sections = [{"id": key, "title": title, "blocks": []} for key, title in schema.TITLES.items()]
    by_id = {s["id"]: s for s in sections}

    def add(n, *blocks, topic=None):
        # Numbered inputs refer to the stable AI topic contract, not display order.
        key = schema.LEGACY[n-1] if isinstance(n, int) else n
        topic = topic or {"flow": "market", "price": "market", "valuation": "scenarios"}.get(key, key)
        by_id[schema.MERGED.get(key, key)]["blocks"].extend(dict(b, topic=topic) for b in blocks)

    recent = ranked_events(events, today)
    decision = digest.decisions(asset, tech, model, fin, sector, mood, recent, scenarios, ai, state, today.isoformat())
    add(1, para(asset["name"] + "（" + asset["symbol"] + "）" + asset["type"] +
                "研究，資料截至 " + today.isoformat() + "。", "已確認的事實"),
        para("市場狀態 " + tech.get("state", "未評估") + "。研究評分 " + rating["label"] + "。", "規則解讀"),
        table(("決策摘要", "觀察結果", "依據與限制"), decision))
    if stable:
        last = stable[-1]
        add("price", table(("區間", "起日", "迄日", "點位報酬" if is_index else "還原報酬"), [
            (str(n)+" 交易日", stable[-1-n]["date"], last["date"],
             fmt(100*(last["adjusted"]/stable[-1-n]["adjusted"]-1), "%"))
            for n in (5, 20, 60, 120, 252) if len(stable) > n]),
            para("日線截至 " + last["date"] + "，短於比較期的資料不補值。", "行情基準"))
    add(2, table(("價格", "日期", "幣別", "市場狀態"),
                 [(fmt(price), price_date or "未取得", asset["currency"], tech.get("state", "未評估"))]))
    add(2, para(quality["reason"], "行情基準"))
    calendar_info = quality["calendar"]
    if calendar_info["count"]:
        add(2, para("近期缺日 " + "、".join(calendar_info["latest"]) +
                    f"。末段連續 {calendar_info['consecutive']} 筆，技術指標由此段重新計算。", "日線核對"))
    if changeset["examples"]:
        add(2, table(("原始資料（最多八筆）", "觀測鍵", "前次", "本次"),
                     [("收盤／還原價" if r["series"] == "quotes" else "財務",
                       r["key"], r["before"], r["after"]) for r in changeset["examples"]]))
    if quality["alignment"]:
        add(2, para(quality["alignment"]["target"] + " · " + quality["alignment"]["status"], "日線核對"))
    if quality["intraday"]:
        live = quality["intraday"]
        add(2, para(f"{live['date']} {live['price']} {asset['currency']}，不參與估值", "盤中參考"))
    if quality["retry"]:
        add(1, para("僅重取 " + quality["retry"]["name"] + "，其餘公開資料沿用舊快照，未重新執行 AI。", "部分更新"))
    for warning in quality["warnings"]:
        add(2, para(warning, "資料限制"))
    if not usable:
        add(1, para("暫停技術、價格衍生估值與情境計算。" + "；".join(quality["blocks"]), "資料限制"))
    add(18, table(("來源與自動化程度", "取得方式", "本次資料", "限制"),
                  [(r["name"], r["mode"], r["status"], r["detail"]) for r in quality["access"]]))
    add(18, table(("資料健康中心", "取得方式", "狀態", "最近資料期", "影響", "原因"),
                  [(s["name"], s["mode"], s["status"], s["date"] or "未知", s["impact"], s["detail"] or "—")
                   for s in quality["sources"]]))
    if data.get("institutions"):
        inst = data["institutions"]
        add("flow", table(("三大法人", "買賣超股數", "日期"),
                     [(k, fmt(v), inst["date"]) for k, v in inst["net_shares"].items()]),
            para(evidence_link(inst["evidence"]), "資料來源"))
    if (flows or fund_history.get("fund")) and valid_rows:
        windows = capital.windows(stable, flows, fund_history.get("fund", []), {}, asof)
        add("flow", table(("日曆日", "觀測期間", "項目", "已觀測合計", "有效日／日線數"), [
            (days+" 日", w["start"]+" ～ "+w["end"], label, fmt(w["summary"][key]["sum"]),
             str(w["summary"][key]["count"])+"/"+str(len(w["days"]))+(" · 行情未覆蓋全期" if w["partial"] else ""))
            for days, w in windows.items() for key, label in (
                ("total", "三大法人淨額（股）"), ("units", "申贖單位"), ("amount", "估計申贖額 "+asset["currency"]))
            if (key == "total" and flows) or (key != "total" and fund_mode)]),
            para("只加總可配對日，缺值不補零。分母為已取得行情日數。每日明細與餘額見研究總覽的籌碼與量價。", "資料限制"))
    if rating.get("reason"):
        add(3, para(rating["reason"]+" 版本 "+rating["version"]+"。涵蓋率衡量權重完整度，並非統計信心。", "評分方法"))
    add(3, para(rating["evidence"], "來源品質"))
    if rating.get("horizon"):
        add(3, para("90 起高度正向、80 起正向、70 起偏正向、60 起中立、50 起偏負向、低於 50 負向。"
                    "各分項限制在 0～100 分。缺任一維度不產生完整總分，不用 AI 補分。", "評分方法"))
    if asset["type"] == "股票":
        add(3, para("基本面子項採 50＋2×三年複合成長率、50＋年增率、30＋3×ROE。財務健康採盈餘現金轉換率×0.8、"
                 "利息保障倍數×12.5、流動比率×50、權益比率。估值取 100 減歷史百分位。百分比以百分數代入。", "計分規則"))
    add(3, para(rating["label"] + "。評估權重涵蓋率 " + str(rating["coverage"]) + "%。"
                + ("完整總分 " + fmt(rating["total"]) if rating["total"] is not None else
                   "已評項目加權得分 " + fmt(rating["weighted_points"]) + "，其餘未評估。")),
        table(("項目", "權重", "分數", "依據"),
              [(rating["labels"][k], str(rating["weights"][k])+"%", fmt(v["score"]), v["rationale"])
               for k, v in rating["items"].items()]),
        para("評分代表研究條件，無法視為上漲機率或交易訊號。"))
    if review["changes"]:
        add(3, table(("同版維度", "前次", "本次", "前次評分依據", "本次評分依據"),
                     [(rating["labels"][k], fmt(v["before"]), fmt(v["after"]), v["prior"] or "未記錄", v["reason"])
                      for k, v in review["changes"].items()]))
    if recent:
        add(4, table(("發布／事件日", "時段／可反應日", "事件分類", "類型／來源", "摘要", "方向／程度", "可信度／期限", "反映股價", "等級", "連結"),
            [((e.get("published") or "未知") + "／" + (e.get("event_date") or "未知"),
              (e.get("local_time") or "時間未知") + " · " + e.get("session", "未知") + "／" + (e.get("effective_session") or "未知"),
              e["category"], e.get("kind", "") + "／" + (e.get("source") or "未知") + " · " + e["tier"] + " · " + digest.status(e), e.get("summary") or e["title"],
              e["sentiment"] + "／" + str(e["impact"]) + " · " + e["method"], (str(e.get("confidence") or
              ("官方來源" if e.get("official") else "待核實")) + "／" +
              e.get("horizon", "待評估")),
              digest.pricing(e), e.get("level", "L1"),
              " ".join(x["url"] for x in e["reports"] if x.get("url"))) for e in recent[:100]]))
        add(4, para("已確認限官方原文且方向明確。未判讀不歸為中立。S 官方公告、A 政府統計、B 媒體或法人觀點、C 社群、D 傳聞。來源分級不代表事件已證實。", "研究方法"))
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
    counts = timing["counts"]
    add(5, para(f"近 30 日研究摘要 {timing['researchDate']} 共 {counts['research']} 筆，"
                f"行情日 {asof} 可反應 {counts['public']} 筆，當時有取得與計算紀錄 {counts['forward']} 筆。"
                "研究評分依公開資訊重建，未視為當時已執行的訊號。", "樣本時點"))
    for kind, label in (("earnings_call", "法說會紀錄"), ("guidance", "財測與展望，非實績")):
        selected = [e for e in events if lineage.category(e) == kind and e.get("published") and e["published"] <= today.isoformat()]
        if selected:
            add(6, table((label, "發布日", "來源"), [(e["title"], e["published"], e.get("url")) for e in selected]))
    if is_index:
        add(6, para("指數以點數呈現，無公司財報、每股盈餘或基金持股估值。", "研究方法"))
    elif asset["type"] == "ETF":
        fund = holdings.view(asset, data.get("fund", {}), asof)
        audit = fund["audit"]
        add(6, para(audit["use"]+"。"+audit["reason"]+f" 原始權重 {audit['raw']:.2f}% ，可用 {audit['usable']:.2f}%。", "持股核對"))
        add(6, para("ETF 追蹤指數 " + str(fund.get("index") or "未取得") +
                    "，類型 " + str(fund.get("type") or "未取得") + "。", "已確認的事實"),
            para("揭露持股 " + fmt(fund.get("count")) + " 檔，前五大權重 " +
                 fmt(fund.get("top5_weight"), "%") + "。", "已確認的事實"))
        if fund.get("holdings"):
            add(6, table(("成分", "代號", "權重", "產業"),
                         [(r.get("name") or "未取得", r.get("symbol") or "未取得", fmt(r["weight"], "%"), r.get("sector") or "未取得")
                          for r in fund["holdings"][:30]]))
        if fund.get("sectors"):
            add(6, para("產業權重依可取得的持股彙整，揭露權重合計 " + fmt(fund.get("disclosed_weight"), "%") + "。"),
                table(("產業", "已揭露權重"), [(k, fmt(v, "%")) for k, v in
                                                  sorted(fund["sectors"].items(), key=lambda x: -x[1])]))
        if fund.get("flow"):
            flow = fund["flow"]
            add("flow", table(("項目", "數值"), [("流通單位", fmt(flow["outstanding_units"])),
                ("單位淨變化", fmt(flow["net_unit_change"])), ("每單位淨值", fmt(flow["nav"])),
                ("申贖金額粗估", fmt(flow["estimated_flow"], asset["currency"]))]),
                para("申贖粗估為單位變化乘以淨值，需留意分割及資料日期。" + evidence_link(flow["evidence"])),
                topic="fundamentals")
        if ai.get("fund_details"):
            add(6, table(("基金項目", "資料", "期間", "來源"),
                [(r["name"], r["value"], r["period"], " ".join(r["urls"])) for r in ai["fund_details"]]))
        add(6, para("費用、資金流及追蹤誤差須依發行商揭露或下方引用資料確認。"))
    else:
        add(6, table(("財務時點核對 · "+asof, "筆數"), quality["factAudit"]["counts"].items()))
        all_fin = {**fin["latest"], **fin["derived"], **fin["comparisons"]}
        if all_fin:
            add(6, table(("指標", "數值", "期間", "來源"),
                [(METRICS.get(k, k.replace("_yoy", " 同期變動")), fmt(v["value"], v["unit"]),
                  v.get("period") or "未知", evidence_link(v.get("evidence", {})))
                 for k, v in all_fin.items()]))
        else:
            add(6, para("尚無可用的財務數值。"))
        hist_rows = [r for r in known if r.get("value") is not None]
        if len(hist_rows) > len(fin["latest"]):
            add(6, table(("歷史指標", "期間", "口徑", "數值", "來源"),
                [(METRICS.get(r["metric"], r["metric"]), r["period"], basis(r), fmt(r["value"], r["unit"]),
                  evidence_link(r["evidence"])) for r in hist_rows]))
    if not fund_mode or sector["series"]:
        add(7, para(sector["sector"] + " · " + sector["cycle"] + "。" + sector["reason"],
                    "資料限制" if sector["cycle"] == "未評估" else "研究推論（本機資料待核實）"))
    if sector["series"]:
        add(7, table(("季末", "產業營收年增率", "發布日", "本機來源（待核實）"),
                     [(r["period"], fmt(r["value"], "%"), r["date"], r["source"] + " " + r["url"])
                      for r in reversed(sector["series"])]))
    if sector["outlook"]:
        add(7, table(("年", "未來情境推論", "發布日", "來源（待核實）"),
                     [(r["years"], r["text"], r["date"] or "未知", r["source"] + " " + " ".join(r.get("urls") or [r["url"]]))
                      for r in sector["outlook"]]))
    if sector["indicators"]:
        for section, metrics in (("flow", {"外資持股", "大戶持股", "融資餘額", "融券餘額"}),
                                 (6, {"地區權重", "年費率", "經理費率"}), (4, {"評級", "市場預期"}),
                                 (7, {"市占率", "供給", "需求", "庫存", "資本支出", "產業規模", "產業成長", "總經"})):
            entries = [r for r in sector["indicators"] if r["metric"] in metrics]
            if entries:
                add(section, table(("指標", "觀測日", "數值", "口徑與假設", "發布或取得日", "來源"),
                    [(r["metric"]+" · "+r["name"], r["period"], fmt(r["value"], r["unit"]),
                      r["note"], r["date"], r.get("status", "本機補充，待核實")+" · "+r["source"]+" "+r["url"]) for r in entries]))
    def citation(r):
        return " ".join([r["status"], r["source"], r["date"] or "日期未知", *r["urls"]])
    if sector["impacts"]:
        add(7, table(("趨勢", "方向", "程度", "時間", "可能性", "價格反映", "論點影響", "來源"),
            [(r["name"], r["direction"], fmt(r["impact"]), r["timing"], r["likelihood"],
              digest.pricing(r), r["thesis_effect"], citation(r)) for r in sector["impacts"]]))
    if sector["nodes"]:
        add(8, table(("角色", "企業／環節", "關係", "來源"),
                    [(r["role"], r["name"], r["relation"], citation(r)) for r in sector["nodes"]]))
    if sector["peers"]:
        add(9, table(("企業", "指標", "數值", "期間", "來源"),
                    [(r["name"], r["metric"], fmt(r["value"], r["unit"]), r["period"],
                      citation(r)) for r in sector["peers"]]))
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
    add_model_sections(add, model, risk, performance, alternatives, data, asset["currency"])
    if fund_mode:
        add("valuation", para("ETF 採同日淨值折溢價與含息追蹤品質，缺少配對資料時不套用公司估值。", "研究方法"),
            table(("基金指標", "數值", "期間"), [(r["name"], fmt(r["value"], r["unit"]), r["period"])
                  for r in model["metrics"] if r["name"] in ("收盤折溢價", "年化追蹤誤差", "累積追蹤差距")]))
    elif is_index:
        inputs = data.get("inputs", {})
        multiples = [k.upper()+" "+fmt(inputs[k]," 倍") for k in ("pe","pb")
                     if usable and inputs.get("date") == price_date and finite(inputs.get(k)) and inputs[k] > 0]
        add("valuation", para("、".join(multiples) or "缺少同日可核對的指數估值。", "外部補充資料，待核實" if multiples else "資料限制"))
    if asset["type"] == "股票" and not any("EPS ×" in g["method"] for g in alternatives):
        add(11, para("缺少近四季正 EPS、成長依據或歷史 PE 分位，或估值方法不適用。歷史報酬情境不含獨立估值假設。", "資料限制"))
    if scenarios:
        for group in scenarios:
            basis_label = "還原報酬等值，非預估除息後市價" if group["basis"] == "adjusted" else "價格報酬"
            add(11, para(str(group["months"]) + " 個月，" + group["method"] + " · " + basis_label, "未來情境預測"),
                table(("情境", "價格區間", "報酬區間", "假設", "假設權重（非機率）", "觸發／風險", "失效條件"),
                [(b["case"], (fmt(b.get("low_price")) + "～" + fmt(b.get("high_price"))),
                  fmt(b["low_return"], "%") + "～" + fmt(b["high_return"], "%"),
                  b.get("assumptions", "缺少假設") + " " + b.get("driver_note", ""),
                  fmt(b.get("weight"), "%"), (b.get("triggers", "") + " " + b.get("risks", "")).strip(),
                  b["invalidation"])
                 for b in group["bands"]]))
            for b in group["bands"]:
                if b.get("rationale"):
                    add(11, para(b["case"]+" · "+b["rationale"]+" "+" ".join(b.get("urls", [])),
                                 "AI 情境依據，待核實"))
        covered = {g["months"] for g in scenarios}
        gaps = [str(m) for m in HORIZONS if m not in covered]
        if gaps:
            add(11, para("、".join(gaps)+" 個月缺少足夠的歷史樣本或估值依據，未建立情境。", "資料限制"))
    else:
        add(11, para("價格或估值資料不足，無法建立有依據的價格情境。"))
    progress = evaluation.progress(hist, quality["blocks"])
    add(11, table(("月", "狀態", "有效樣本", "尚缺", "最少日線", "判定依據"),
                  [(r["months"], r["status"], r["valid"], r["missing"], r["minimum"], r["reason"]) for r in progress]),
        para("有效樣本為互不重疊的已到期目標，至少 39 筆校準與 40 筆測試。模擬百分位不代表通過校準。", "校準進度"))
    if hist:
        add(11, para("逐期回測只使用當時已結束的還原報酬。訓練可重疊，驗證目標不重疊。"
                     "下表覆蓋率為原始情境外界。可能受資料商事後修訂影響。", "樣本外回測"),
            performance_table([dict(method=g["method"], months=g["months"], version=g["version"],
                                    basis=g["basis"], **g["validation"]) for g in hist]),
            para("各期先用 39 筆絕對誤差固定半徑，另留至少 40 筆測試。50%、80%、95% 覆蓋率"
                 "須分別落在 ±10、±8、±5 百分點內，三層全通過才列出校準區間。", "區間校準"))
        checks = [(g["months"], g["walk"]["calibration"]) for g in hist]
        add(11, table(("月", "校準筆數", "測試筆數", "測試覆蓋率（50／80／95）", "判定"),
             [(m, c["fit"], c["test"], "／".join(fmt(t["coverage"]*100, "%") if t["coverage"] is not None
              else "—" for t in c["checks"]) or "—", c["reason"]) for m, c in checks]))
        intervals = [(m, str(t["level"])+"%", *[fmt(v, "%") for v in t["bounds"]])
                     for m, c in checks for t in c["intervals"] if c["passed"]]
        if intervals:
            add(11, table(("月", "目標覆蓋率", "校準報酬下界", "校準報酬上界"), intervals))
    sims = [(g["months"], g["simulation"]) for g in alternatives if "simulation" in g]
    if sims:
        s = sims[0][1]
        add(11, para(f"{s['start']} 至 {s['end']}，年化對數波動 {s['volatility']:.2f}%。"
                     f"重抽 21 日還原報酬區塊，種子 {s['seed']}，每期 {s['n']} 條路徑。"
                     "僅反映模型條件，無法涵蓋未發生過的衝擊。尾損以正值表示損失。", "蒙地卡羅"),
            table(("月", "條件式虧損比例", "P5", "P25", "P50", "P75", "P95", "VaR 95%", "CVaR 95%"),
                  [(m, fmt(t["loss"]*100, "%"), *[fmt(v, "%") for v in t["percentiles"]],
                    fmt(t["var"], "%"), fmt(t["cvar"], "%")) for m, t in sims]))
    else:
        add(11, para("行情品質、連續樣本或變異不足，未執行蒙地卡羅。僅供檢視可用的假設情境。", "資料限制"))
    indicators = risk_panel.panel(asset, original, valid_rows, model, events, asof, quality["pe_ok"])
    add(13, table(("八大風險", "觀察指標", "數值或狀態", "資料日或財期", "解讀與缺口", "來源"),
                  [(x["kind"], x["label"], fmt(x["value"], x["unit"]) if x["value"] is not None else x["status"],
                    x["date"] or "—", x["note"], x["ref"].get("url") or x["ref"].get("source") or "—")
                   for x in indicators]))
    add(13, table(("風險", "模型未涵蓋的因素"), list(portfolio.DISCLOSURES.items())))
    if is_index:
        add(11, para("指數僅使用點位與可用情境，無公司估值。情境範圍不代表統計信賴區間。", "研究方法"))
    else:
        add(11, para("短期優先歷史分位帶，其餘按個股或持股模型、AI、歷史分位帶、區塊重抽逐期補齊。"
                 "EPS 成長中樞採外部假設或三年成長率，限制在 −15%～20%，上下壓力各 5～15 個百分點，"
                 "PE 一年內逐步移至歷史第 10、25、75、90 百分位。情境區間非信賴區間，權重未知時不配置。"
                 "歷史報酬無法保證未來。", "研究方法"))
    calendar = digest.catalysts(ai, today.isoformat())
    if calendar:
        add(14, table(("事件", "日期", "來源"),
                      [(r["name"], r["date"], " ".join(r["urls"])) for r in calendar]),
            para("未來日期取自 AI 引用，請核對原始公告。", "資料限制"))
    else:
        add(14, para("未取得附日期與來源的未來事件。", "資料限制"))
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
    add("monitor", para(decision[-1][1], "後續觀察"))
    add(17, *[para(c, "前次比較") for c in changes])
    sources = list(data.get("sources", [])) + [r["evidence"] for r in data.get("facts", [])]
    if data.get("institutions"):
        sources.append(data["institutions"]["evidence"])
    if data.get("fund", {}).get("flow"):
        sources.append(data["fund"]["flow"]["evidence"])
    if data.get("fund", {}).get("holdings_evidence"):
        sources.append(data["fund"]["holdings_evidence"])
    sources += [r["evidence"] for r in data.get("macro", {}).values()]
    sources += [dict(s, origin="AI") for s in ai.get("sources", [])]
    for group in ("nodes", "peers", "impacts", "series", "outlook", "indicators"):
        for row in sector[group]:
            for url in row.get("urls") or [row["url"]]:
                sources.append(dict(source=row["source"], url=url,
                                    published=None if row.get("status", "").startswith("取得日") else row["date"],
                                    official=row.get("status") == "官方歷史公告"))
    if data.get("inputs"):
        sources.append(data["inputs"]["evidence"])
    sources += [e for e in events if e.get("url")]
    sources += [r for e in events for r in e["reports"] if r.get("url")]
    unique = {}
    for source in sources:
        if source.get("url"):
            unique.setdefault(source["url"], source)
    add(18, table(("來源", "發布日", "事件日", "官方", "來源分級", "連結"),
                  [(s.get("source", ""), s.get("published") or "未知", s.get("event_date") or "未知",
                    "是" if s.get("official") and s.get("origin") != "AI" else "待核實",
                    s.get("tier") or source_tier(s), url)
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
    chart_ai = dict(ai, calendar=calendar, chain=sector["nodes"], trends=sector["impacts"], competitors=sector["peers"])
    history = [r for r in history if (r.get("date") or "") <= asof and (r.get("price_date") or "") <= asof]
    charts = chart_data(asset, data, chart_ai, tech, mood, scenarios, events, history, price, asof)
    if sector["series"]:
        charts[5].update(kind="line", data=[{"name": "產業營收年增率", "points": [
            {"x": r["period"], "y": r["value"]} for r in sector["series"]]}],
            note="單位 % · 本機補充，待核實，見第 8 節")
    pe_series = model.get("multiples", {}).get("pe", {})
    if pe_series.get("points"):
        points = [dict(x=d, y=v) for d, v in pe_series["points"]]
        charts[4].update(data=[dict(name="月末 PE", points=points)], note="過往月末本益比（倍）· FinMind 或本機快照，詳見第 16 節")
    return {"chartContext": chart_context(data, ai, today.isoformat(), not usable),
            "quantVersion": 2, "timing": timing, "_observations": observations, "calibration": progress,
            "version": schema.REPORT_VERSION, "asset": asset, "date": today.isoformat(),
            "quality": quality, "sections": sections, "charts": charts,
            "calculations": {**fin["derived"], **fin["comparisons"]} if asset["type"] != "ETF" else {},
            "model": model, "risk": risk, "performance": performance, "_forecast_log": ledger,
            "alternatives": alternatives, "industry": sector, "flows": flows, "fund_history": fund_history,
            "snapshot": snapshot, "rating": rating, "score_review": review, "sentiment": mood, "scenarios": scenarios,
            "events": events, "changes": changes, "errors": errors}


def chart_data(asset, data, ai, tech, mood, scenarios, events, history, price, cutoff=None):
    currency = asset["currency"]
    stamp = date.today().isoformat()
    source = "資料截至 " + stamp + "；來源詳見報告第 16 節"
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
    cutoff = cutoff or (data.get("quote") or {}).get("date") or max(
        (r["date"] for r in data.get("prices", [])), default=stamp)
    facts = availability.known(data, cutoff, asset["market"])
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
    pe_values = {r["price_date"]: r["pe"] for r in history
                 if r.get("price_date") and r["price_date"] <= cutoff and r.get("pe") is not None}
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
    mood_by_day = {r["date"]: r["index"] for r in mood["timeline"] if r["index"] is not None}
    price_by_day = {r["date"]: r["close"] for r in series}
    matching = sorted(set(mood_by_day) & set(price_by_day))
    base = price_by_day[matching[0]] if matching else None
    chart("市場情緒與股價對照", "line", [
          line("情緒指數", [(d, mood_by_day[d]) for d in matching]),
          line("股價變化 %", [(d, (price_by_day[d]/base-1)*100) for d in matching])],
          "滾動 7 日有效樣本不足 5 筆不顯示，僅連接有資料的日期。情緒為 -100～100，股價為相對首日變化百分比")
    chart("新聞事件與股價時間軸", "timeline",
          [{"title": e["title"], "date": e.get("effective_session"),
            "detail": "參考股價 " + fmt(price_by_day.get(e.get("effective_session"))),
            "urls": [e["url"]]}
           for e in events if e.get("effective_session") in price_by_day][:30],
          currency + "，以首個可反應交易日對照，僅有發布日時無法辨識盤後消息")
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
           for r in ai.get("calendar", []) if r.get("date", "") >= stamp], "AI 引用日期，待核實")
    return charts
