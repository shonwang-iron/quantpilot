"""Reader-facing decision table and evidence labels, derived exclusively from this snapshot."""

from .quality import day
from .industry import safe_url


def pricing(row):
    """A headline or an uncited model label alone cannot establish market expectations."""
    value = row.get("priced_in")
    if (value not in ("已反映", "完全反映", "可能已反映", "部分反映", "尚未反映", "未反映", "可能未反映")
            or row.get("pricing_basis", "").strip() in ("", "未知", "未評估", "資料不足")
            or not any(safe_url(u) for u in row.get("pricing_urls", []))
            or status(row) == "未證實傳聞" or row.get("relevant") is False):
        return "未知"
    return value


def status(event):
    if event.get("kind") == "尚未證實的市場傳聞" or event.get("tier") == "D":
        return "未證實傳聞"
    if event.get("official"):
        return "官方原文待核" if event.get("origin") == "AI" or event.get("method") == "AI 分類" else "官方公告"
    return "待核實"


def category(event):
    """Direction concerns the disclosed event, never a prediction about the price."""
    evidence = status(event)
    if evidence == "未證實傳聞":
        return "未經證實的傳聞"
    score = event.get("score")
    if score not in (-1, 0, 1) or event.get("relevant") is False:
        return "方向待核對"
    if score == 0:
        return "中立事件"
    confirmed = evidence == "官方公告" and event.get("method") == "來源分類"
    return ("已確認" if confirmed else "潛在") + ("利多" if score > 0 else "利空")


def catalysts(ai, date):
    rows = [r for r in ai.get("calendar", []) if day(r.get("date")) and r["date"] >= date and r.get("urls")]
    return sorted(rows, key=lambda r: r["date"])


def decisions(asset, tech, model, fin, sector, mood, events, scenarios, ai, state, date):
    rows = []

    def add(title, text, basis):
        rows.append([title, text or "未評估", basis if text else "資料不足"])

    def listed(items):
        return "、".join(str(v) for v in items if v)

    def band(b):
        return (f"{b['low_price']:.2f}～{b['high_price']:.2f} {asset['currency']} "
                f"（{b['low_return']:+.1f}%～{b['high_return']:+.1f}%）")

    add("目前趨勢", tech.get("state"), "技術規則 · 第 4 節")
    forecasts = {g["months"]: g for g in scenarios}

    def outlook(months, case):
        g = forecasts.get(months)
        if g:
            b = next((b for b in g["bands"] if b["case"] == case), None)
            if b:
                return band(b) + (" · 還原等值" if g.get("basis") == "adjusted" else "")

    for title, months in (("短期", 1), ("中期", 6), ("長期", 36)):
        add(f"{title} · {months} 月基準", outlook(months, "Base"), "情境假設 · 第 10 節")
    if asset["type"] == "股票":
        changes = fin["comparisons"]
        growth = []
        for k, title in (("revenue", "營收"), ("eps", "EPS")):
            item = changes.get(k+"_yoy") or changes.get(k+"_ytd_yoy")
            if item:
                growth.append(f"{item['period']} {title}年增 {item['value']:+.2f}%")
        add("基本面成長", listed(growth), "財報同比 · 第 6 節")
        add("估值位置", listed(f"{k.upper()} 歷史第 {v['percentile']:.1f} 百分位"
                          for k, v in model.get("multiples", {}).items() if v.get("percentile") is not None),
            "可比月份 · 第 7 節")
    elif asset["type"] == "ETF":
        add("追蹤指數", model.get("index"), "基金揭露 · 第 6 節")
        track = model.get("tracking")
        add("追蹤品質", f"年化追蹤誤差 {track['error']:.2f}%" if track else None, "含息配對 · 第 7 節")
    else:
        add("指數口徑", "點位，無公司盈餘及基金追蹤誤差", "第 7 節")
    add("產業趨勢", sector["cycle"] if sector["cycle"] != "未評估" else None, "產業資料推論 · 第 8 節")
    w = mood["windows"]["30"]
    add("30 日情緒", (f"{w['label']} {w['index']:+.1f}" if w["index"] is not None else "樣本不足")
        + f"（有效 {w['count']} 筆）", "去重樣本 · 第 9 節")
    for score, label in ((1, "潛在利多"), (-1, "潛在利空")):
        names = [e["title"] for e in events if e.get("score") == score and e.get("url")]
        add(label, listed(names[:3]), "事件方向推論 · 第 9 節")
    add("未來催化事件", listed(f"{r['date']} {r['name']}" for r in catalysts(ai, date)), "AI 引用待核實 · 第 13 節")
    for label, accepted in (("可能已反映", ("已反映", "完全反映", "可能已反映")),
                            ("可能尚未充分反映", ("部分反映", "尚未反映", "未反映", "可能未反映"))):
        add(label, listed([e["title"] for e in events if pricing(e) in accepted and e.get("url")][:3]),
            "價格反映推論 · 第 9 節")
    for key, name in (("Bull", "樂觀"), ("Base", "基準"), ("Bear", "悲觀")):
        add("12 月 · "+name, outlook(12, key), "情境假設 · 第 10 節")
    claims = [c["text"] for s in ai.get("sections", []) if s["section"] == 16 for c in s["claims"] if c.get("urls")]
    add("論點成立依據", listed(claims[:3]) or ai.get("thesis"), "AI 草案，待審核 · 第 14 節")
    add("論點失效條件", listed(ai.get("invalidation", [])), "AI 推論 · 第 14 節")
    add("正式論點狀態", ("已建立" if state.get("formal_thesis") else "未建立") +
        ("，有待確認事項" if state.get("pending") else ""), "本機紀錄 · 第 14 節")
    watch = {"股票": "營收與 EPS 年增、估值分位、法人淨額", "ETF": "持股涵蓋率、費用、追蹤差距",
             "指數": "指數點位、相對報酬"}.get(asset["type"], "行情核對")
    add("後續追蹤", watch+"、回撤與重大事件", "觀察建議 · 第 15 節")
    return rows
