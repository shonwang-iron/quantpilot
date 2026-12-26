"""Read-only decision brief. All research evidence comes from the requested snapshot."""
from datetime import date
import hashlib
import json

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


def conclusions(report):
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
    if report["asset"]["type"] == "股票":
        refs = [r.get("evidence", {}).get("url") for r in data.get("facts", [])
                if r.get("metric") in ("revenue", "eps") and (r.get("filed") or "") <= asof]
        add("研究重點", "基本面成長", values.get("基本面成長"), "快照數據", "fundamentals",
            "營收及 EPS 同比，請核對會計期間", links(refs)[:4])
        add("研究重點", "估值位置", values.get("估值位置"), "快照數據", "valuation", "以歷史可比月份為準")
    elif report["asset"]["type"] == "指數":
        add("研究重點", "指數口徑", values.get("指數口徑"), "快照數據", "market", "指數不適用個股獲利及估值評分")
    elif report["asset"]["type"] == "ETF":
        for k in ("追蹤指數", "追蹤品質"):
            add("研究重點", k, values.get(k), "快照數據", "fundamentals", "依基金揭露與含息配對")
    sector = report.get("industry", {})
    add("研究重點", "產業趨勢", values.get("產業趨勢"), "規則推論", "industry", sector.get("reason"),
        [r.get("url") for r in sector.get("series", [])[-3:]])
    add("研究重點", "30 日情緒", values.get("30 日情緒"), "樣本統計", "sentiment",
        "去重樣本，無法單獨推論價格方向")
    groups = {g["months"]: g for g in report.get("scenarios", [])} if not blocked else {}
    for m, case, title in [(1,"Base","短期 · 1 月"), (6,"Base","中期 · 6 月"), (36,"Base","長期 · 36 月"),
                           (12,"Bull","樂觀"), (12,"Base","基準"), (12,"Bear","悲觀")]:
        g = groups.get(m, {})
        b = next((r for r in g.get("bands", []) if r["case"] == case), {})
        key = "12 月 · "+title if m == 12 else title+"基準"
        value = values.get(key)
        if b and not value:
            value = f"{b['low_price']:.2f}～{b['high_price']:.2f} {currency}"
        note = [g.get("method"), b.get("assumptions")]
        for k, label in (("triggers", "觸發"), ("risks", "風險"), ("invalidation", "失效")):
            if b.get(k):
                note.append(label+" · "+b[k])
        add("12 月情境" if m == 12 else "期間觀點", title, value if not blocked else None,
            "未來情境預測", "scenarios", "。".join(filter(None, note)) or "缺少可比情境或有效行情",
            b.get("urls", []))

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
    catalysts = digest.catalysts(study, asof)
    for r in catalysts[:6]:
        add("事件與預期", r["date"], r["name"], "AI 引用待核", "calendar", "預定日期可能變動", r["urls"])
    if not catalysts:
        add("事件與預期", "未來催化事件", None, "", "calendar", "未記錄有日期及引用的未來事件")
    references = {ai.canonical_url(r["url"]) for r in [*study.get("sources", []), *data.get("sources", [])]
                  if safe_url(r.get("url"))}
    priced = [e for e in events if digest.pricing(e) != "未知" and any(
        ai.canonical_url(u) in references for u in links(e.get("pricing_urls", [])))]
    for e in priced[:6]:
        add("事件與預期", "反映程度 · "+digest.pricing(e), e["title"], "AI 分析推論", "news",
            e["pricing_basis"], [e["url"], *e["pricing_urls"]])
    if not priced:
        add("事件與預期", "市場已反映程度", "未知", "", "news", "缺少事前預期與價格反應的對照證據，不從漲跌或情緒推估")

    known = {ai.canonical_url(s["url"]) for s in study.get("sources", []) if safe_url(s.get("url"))}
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
    add("論點與追蹤", "論點失效條件", "、".join(study.get("invalidation", [])), "AI 分析推論",
        "thesis", "草案條件須人工核對")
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
                            text=entry["answer"], warnings=audit["warnings"], urls=links(audit["urls"]),
                            matched=audit["matched"]))
    log = sorted(state.get("approvals", []) + state.get("returns", []), key=lambda r: r.get("at", ""), reverse=True)
    manifest = report.get("manifest") or {}
    return dict(key=key, stamp=stamp, date=report["date"], name=report["asset"]["name"],
                run=manifest.get("run"), dataset=manifest.get("dataset"), versions=manifest.get("versions", {}),
                fingerprint=fingerprint, cards=conclusions(report), manual=audited, current=current,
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
