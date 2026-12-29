"""Read-only decision brief. All research evidence comes from the requested snapshot."""
from datetime import date
import hashlib
import json
import math

from . import ai, backtests, digest, manual, market, schema, thesis
from .industry import safe_url
from .sampling import ranked_events


def links(urls):
    return list(dict.fromkeys(u for u in urls if safe_url(u)))


def snapshot(folder):
    path = folder / "report.json"
    if path.resolve() != path or not (folder / "dashboard.html").is_file():
        raise ValueError("研究快照路徑無效")
    raw = path.read_bytes()
    report = json.loads(raw)
    asset = report["asset"]
    if asset["market"]+"-"+asset["symbol"] != folder.parent.name:
        raise ValueError("研究快照與標的不符")
    return report, hashlib.sha256(raw).hexdigest()


def section_number(report, key):
    if not report.get("sections"):
        return None
    order = schema.SECTIONS if schema.modern(report) else schema.LEGACY
    if order == schema.SECTIONS:
        key = schema.MERGED.get(key, key)
    else:
        key = {"valuation": "scenarios", "monitor": "outlook"}.get(key, key)
    for i, section in enumerate(report.get("sections", []), 1):
        if section.get("id", order[i-1] if i <= len(order) else None) == key:
            return i


def cited_urls(urls, references):
    return [u for u in links(urls or []) if ai.canonical_url(u) in references]


def source_index(rows, cutoff):
    return {ai.canonical_url(r["url"]) for r in rows if safe_url(r.get("url"))
            and (r.get("published") or "")[:10] <= cutoff}


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def scenario_terms(report):
    """Project saved bands only. Never rebuild old assumptions with today's rules."""
    research = report.get("research") or {}
    known = source_index((research.get("ai") or {}).get("sources", []), report["date"])
    quote = report.get("quality") or {}
    asset = report["asset"]
    currency = "點" if asset["type"] == "指數" else asset["currency"]
    market_url = market.evidence(research.get("data") or {}).get("url")
    periods = []
    for months in (1, 3, 6, 12, 36):
        matches = [r for r in report.get("scenarios", []) if r.get("months") == months]
        group = matches[0] if len(matches) == 1 else {}
        method = group.get("method") or ""
        cases = []
        for key, label in (("Bull", "樂觀"), ("Base", "基準"), ("Bear", "悲觀")):
            rows = [r for r in group.get("bands", []) if r.get("case") == key]
            band = rows[0] if len(rows) == 1 else {}
            urls = cited_urls(band.get("urls"), known)
            lo, hi = band.get("low_price"), band.get("high_price")
            reason = ""
            if quote.get("blocks"):
                reason = "行情停用 · " + "、".join(quote["blocks"])
            elif not band or not method:
                reason = "缺少唯一同版情境或方法"
            elif ("AI" in method or band.get("urls")) and not urls:
                reason = "缺少同版 AI 引用，略過情境"
            elif not (number(lo) and number(hi) and 0 <= lo <= hi):
                reason = "價格範圍缺漏或矛盾"
            if reason:
                band, urls, lo, hi = {}, [], None, None
            elif group.get("basis") == "adjusted":
                urls = links([*urls, market_url])
            cases.append(dict(case=key, label=label, low=lo, high=hi, probability=None,
                              assumptions=band.get("assumptions"), triggers=band.get("triggers"),
                              risks=band.get("risks"), invalidation=band.get("invalidation"),
                              rationale=band.get("rationale") or band.get("driver_note"),
                              reason=reason, urls=urls))
        periods.append(dict(months=months, method=method, version=group.get("version"),
                            date=quote.get("date"), currency=currency, basis=group.get("basis"),
                            section=section_number(report,"scenarios"), cases=cases))
    return periods


def conclusions(report, terms=None):
    research = report.get("research") or {}
    data, study = research.get("data") or {}, research.get("ai") or {}
    asof = report["date"]
    events = ranked_events(report.get("events", []), date.fromisoformat(asof))
    events = [e for e in events if safe_url(e.get("url")) and e.get("relevant") is not False]
    source = market.evidence(data)
    summary = next((b["rows"] for s in report.get("sections", []) for b in s.get("blocks", [])
                    if b.get("headers", [])[:1] == ["決策摘要"]), [])
    values = {r[0]: r[1] for r in summary if len(r) >= 2}
    cards = []

    def add(group, title, value, kind, key, note="", urls=()):
        missing = not value or value in ("未評估", "未知", "資料不足")
        cards.append(dict(group=group, title=title, value=value or "未評估", kind="資料缺口" if missing else kind,
                          section=section_number(report, key), note=note, urls=links(urls)))

    quote = report.get("quality", {})
    currency = "點" if report["asset"]["type"]=="指數" else report["asset"]["currency"]
    blocked = quote.get("blocks") or []
    price = quote.get("price") if not blocked else None
    add("研究重點", "最近收盤", f"{price} {currency}" if price is not None else None,
        "快照數據", "market", " · ".join(blocked) or quote.get("date") or "報價日未記錄", [source.get("url")])
    add("研究重點", "目前趨勢", values.get("目前趨勢") if not blocked else None,
        "規則推論", "technical", "技術訊號僅供輔助", [source.get("url")])
    rating = report.get("rating", {})
    score = rating.get("total")
    add("研究重點", "研究評分", f"{score} / 100" if score is not None else None, "規則推論", "rating",
        rating.get("label") or "缺少完整評分，未重新分配權重")
    risk = report.get("risk") or {}
    for field, title in (("drawdown","最大回撤"), ("downside","年化下行波動")):
        amount = risk.get(field)
        valid = not blocked and number(amount) and (amount <= 0 if field == "drawdown" else amount >= 0)
        period = f"{risk['peak']} 至 {risk['trough']}" if field == "drawdown" and risk.get("peak") and risk.get("trough") else quote.get("date")
        add("研究重點", title, f"{amount:.2f}%" if valid else None, "樣本統計", "risks",
            " · ".join(blocked) or (f"{period or asof} · {risk.get('n','未記錄')} 筆" if valid else "缺少有效風險統計"),
            [source.get("url")])
    if report["asset"]["type"] == "股票":
        refs = [r.get("evidence", {}).get("url") for r in data.get("facts", [])
                if r.get("metric") in ("revenue", "eps") and (r.get("filed") or "") <= asof]
        add("研究重點", "基本面成長", values.get("基本面成長"), "快照數據", "fundamentals",
            "營收及 EPS 同比，請核對會計期間", links(refs)[:4])
        add("研究重點", "估值位置", values.get("估值位置") if not blocked else None, "快照數據", "valuation", "以歷史可比月份為準")
    elif report["asset"]["type"] == "指數":
        add("研究重點", "指數口徑", values.get("指數口徑"), "快照數據", "market", "指數不適用個股獲利及估值評分")
    elif report["asset"]["type"] == "ETF":
        fund = data.get("fund") or {}
        model = report.get("model") or {}
        add("研究重點", "追蹤指數", values.get("追蹤指數") or model.get("index"), "快照數據", "fundamentals",
            "依基金揭露", [(fund.get("evidence") or {}).get("url")])
        add("研究重點", "追蹤品質", values.get("追蹤品質"), "快照數據", "valuation",
            model.get("tracking_reason") or "依基金淨值與目標指數含息配對")
        for name in ("可識別持股權重", "最大已揭露部位", "年度總費用率"):
            metric = next((m for m in model.get("metrics", []) if m.get("name")==name
                           and m.get("period") and m["period"] <= asof and number(m.get("value"))), {})
            add("研究重點", name, f"{metric['value']:g}%" if metric else None, "快照數據", "fundamentals",
                " · ".join(filter(None,[metric.get("period"),metric.get("method")])) or "無同版基金揭露")
    sector = report.get("industry", {})
    add("研究重點", "產業趨勢", values.get("產業趨勢"), "規則推論", "industry", sector.get("reason"),
        [r.get("url") for r in sector.get("series", [])[-3:]])
    add("研究重點", "30 日情緒", values.get("30 日情緒"), "樣本統計", "sentiment",
        "去重樣本，無法單獨推論價格方向")
    # Keep the earlier summary cards and the period picker on the same validated bands.
    for term in scenario_terms(report) if terms is None else terms:
        months = term["months"]
        for case in term["cases"]:
            if months == 12:
                group, title = "12 月情境", case["label"]
            elif months in (1, 6, 36) and case["case"] == "Base":
                group = "期間觀點"
                title = {1:"短期", 6:"中期", 36:"長期"}[months]+f" · {months} 月"
            else:
                continue
            value = None if case["reason"] else f"{case['low']:.2f}～{case['high']:.2f} {currency}"
            detail = [term["method"], case["assumptions"]]
            if case["invalidation"]:
                detail.append("失效 · "+case["invalidation"])
            add(group, title, value, "未來情境預測", "scenarios",
                case["reason"] or "。".join(filter(None, detail)), case["urls"])

    known = source_index(study.get("sources", []), asof)
    references = known | source_index(data.get("sources", []), asof)
    events = [e for e in events if e.get("method") != "AI 分類" or cited_urls([e["url"]], references)]
    for sign, label in ((1, "主要利多"), (-1, "主要風險")):
        selected = [e for e in events if e.get("score") == sign and digest.status(e) != "未證實傳聞"][:3]
        for e in selected:
            add(label, e.get("level", "L1")+" · "+digest.category(e), e["title"],
                "AI 分析推論" if e.get("method") == "AI 分類" else "事件分類", "news",
                event_note(e), [e["url"]])
        if len(selected) < 3:
            add(label, "樣本不足", None, "", "news", f"僅有 {len(selected)} 項合格事件，未用傳聞補足三項")
    for e in [r for r in events if digest.status(r) == "未證實傳聞"][:3]:
        add("待核消息", "傳聞", e["title"], "尚未證實的資訊", "news", event_note(e), [e["url"]])
    catalysts = [dict(r, urls=urls) for r in digest.catalysts(study, asof)
                 if r.get("name") and (urls := cited_urls(r["urls"], known))]
    for r in catalysts[:6]:
        add("事件與預期", r["date"], r["name"], "AI 引用待核", "calendar", "預定日期可能變動", r["urls"])
    if not catalysts:
        add("事件與預期", "未來催化事件", None, "", "calendar", "未記錄有日期及引用的未來事件")
    priced = [e for e in events if digest.pricing(e) != "未知" and any(
        ai.canonical_url(u) in references for u in links(e.get("pricing_urls", [])))]
    for e in priced[:6]:
        add("事件與預期", "反映程度 · "+digest.pricing(e), e["title"], "AI 分析推論", "news",
            e["pricing_basis"], [e["url"], *cited_urls(e["pricing_urls"], references)])
    if not priced:
        add("事件與預期", "市場已反映程度", "未知", "", "news", "缺少事前預期與價格反應的對照證據，不從漲跌或情緒推估")

    for section in study.get("sections", []):
        n = section["section"]
        if not 1 <= n <= len(schema.LEGACY) or (blocked and n in (10, 11)):
            continue
        for claim in section["claims"]:
            urls = [u for u in links(claim.get("urls", [])) if ai.canonical_url(u) in known]
            group = "論點與追蹤" if n == 16 else "AI 研究引文"
            title = "論點成立依據" if n == 16 else ai.SECTIONS[n-1]
            kind = claim.get("classification")
            add(group, title, claim["text"] if urls else None, kind if kind in ai.TYPES else "AI 分析推論",
                schema.LEGACY[n-1], "AI 分類與引文仍須核對原文" if urls else "缺少同版搜尋來源，已略過主張", urls)
    if not any(c["title"] == "論點成立依據" and c["urls"] for c in cards):
        add("論點與追蹤", "論點成立依據", None, "", "thesis", "缺少同版 AI 論據")
    thesis_urls = links(u for c in cards if c["title"] == "論點成立依據" for u in c["urls"])
    add("論點與追蹤", "論點失效條件", "、".join(study.get("invalidation", [])) if thesis_urls else None,
        "AI 分析推論", "thesis", "引用為同版論點依據，草案條件須人工核對" if thesis_urls else "缺少同版論點引用", thesis_urls)
    add("論點與追蹤", "下次追蹤", values.get("後續追蹤"), "觀察建議", "monitor")
    return cards


def event_note(e):
    return " · ".join([e.get("source") or "來源未載", "發布 "+(e.get("published") or "未知"),
                       "事件 "+(e.get("event_date") or "未知"), digest.status(e), e.get("tier") or "未分級"])


def view(folder, state, latest):
    report, fingerprint = snapshot(folder)
    stamp, key = folder.name, folder.parent.name
    research = report.get("research") or {}
    proposal = research.get("pending") or {}
    live = state.get("pending") or {}
    current = latest == stamp
    same = current and live.get("id") and live.get("stamp") == stamp and live.get("id") == proposal.get("id")
    review_state = state if same else dict(pending=proposal, open_l3=research.get("open_l3", []))
    gate = thesis.status(review_state, stamp, fingerprint)
    gate["claims"] = thesis.evidence(report, stamp) if proposal else []
    if same and any(not r["ready"] for r in gate["claims"]):
        gate.update(ready=False, reason="主張或 L3 缺少同版原文與獨立反證")
    if same and not thesis.cited(research.get("ai") or {}):
        gate.update(ready=False, reason="缺少同版論點依據")
    if not same:
        gate.update(ready=False, reason="歷史快照僅供檢視" if not current else
                    "舊版草案未綁定快照，請更新 AI 研究" if live else "目前沒有待確認草案")
    if current and not same and state.get("open_l3"):
        gate["events"] = thesis.checks(state["open_l3"], (research.get("supplement") or {}).get("reviews", []))
    audited = []
    for entry in manual.history(folder, report):
        audit = entry["review"]
        audited.append(dict(source=entry["source"], saved=entry["saved"], digest=audit["digest"],
                            text=entry["answer"], proof=audit["proof"], warnings=audit["warnings"], urls=links(audit["urls"]),
                            matched=audit["matched"]))
    log = sorted(state.get("approvals", []) + state.get("returns", []), key=lambda r: r.get("at", ""), reverse=True)
    manifest = report.get("manifest") or {}
    terms = scenario_terms(report)
    return dict(key=key, stamp=stamp, date=report["date"], name=report["asset"]["name"],
                run=manifest.get("run"), dataset=manifest.get("dataset"), versions=manifest.get("versions", {}),
                fingerprint=fingerprint, cards=conclusions(report, terms), terms=terms, manual=audited, current=current,
                formal=state.get("formal_thesis") if current else research.get("formal_thesis"),
                draft=proposal.get("thesis") or (research.get("ai") or {}).get("thesis"),
                pending=live.get("id") if same and live.get("fingerprint")==fingerprint else None,
                gate=gate, log=log[:20] if current else [], changes=report.get("changes", []))


def trace(folder, request):
    """Never recompute signals, open another data vintage or reveal a holdout."""
    report, digest_id = snapshot(folder)
    if digest_id != request.get("fingerprint"):
        raise ValueError("報告已變更，請重新載入")
    root, key = folder.parent.parent, folder.parent.name
    doc = backtests.saved(root, "open", request)
    cfg = doc["config"]
    packet = backtests.packet(root, dict(key=key, version=cfg["version"]))
    if (cfg["key"] != key or packet["stamp"] != folder.name
            or packet.get("manifest") != report.get("manifest")
            or doc["sources"][0]["stamp"] != folder.name):
        raise ValueError("回測與研究快照版本不符")
    data = report.get("research", {}).get("data", {})
    if packet["data"].get("prices") != data.get("prices"):
        raise ValueError("凍結行情與研究快照不符")
    return dict(bars=doc["bars"], run=doc["run"], checksum=doc["checksum"], version=cfg["version"], revision=doc["revision"],
                notice=doc["notice"], start=cfg["start"], end=doc["periodEnd"], engine=doc["engine"],
                source=doc["sources"][0], currency=doc["benchmark"]["asset"]["currency"],
                results=[strategy(row, doc["bars"]) for row in doc["results"]])


def strategy(row, bars):
    bars_by_day = {b["date"]: b for b in bars}
    signals = {s["date"]: s for s in row["indicators"]}
    decisions = {}
    for signal in row["signals"]:
        decisions.setdefault(signal["signal"], []).append(signal)
    fills = {}
    for i, f in enumerate(row["fills"]):
        fills.setdefault(f["order"], []).append(dict(f, ordinal=i+1))
    orders = []
    for order in row["orders"]:
        day = order["signal"]
        orders.append(dict(order=order, indicator=signals.get(day), bar=bars_by_day.get(day),
                           signals=[s for s in decisions.get(day, []) if s["side"] == order["side"]],
                           fills=fills.get(order["id"], [])))
    return dict(name=row["name"], strategy=row["strategy"], summary=row["summary"],
                averages=[dict(fast=i.get("fast"), slow=i.get("slow")) for i in row["indicators"]],
                orders=orders, drawdown=row["maxDrawdown"], excess=row["excess"])
