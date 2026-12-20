"""Build compact, source-indexed excerpts from new or existing snapshots."""

import re
from . import availability, etf, holdings as disclosure, schema
from datetime import date

from .report import METRICS, fmt
from .sampling import history_rows, ranked_events, reliability


def templates(groups, topics, fund):
    presets = {}

    def add(key, label, inputs, questions):
        presets[key] = {"label": label, "groups": inputs.split(), "topics": questions.split()}

    add("quick", "快速研究", "market news mood", "events risk")
    add("long", "長期投資", "market basics industry macro news", "basics industry outlook risk")
    if fund:
        add("etf", "ETF 分析", "market basics news mood macro scenarios", "basics industry events outlook risk")
    elif "value" in topics:
        add("value", "價值投資", "market basics scenarios macro", "basics value outlook risk")
        add("growth", "成長投資", "market basics industry news", "basics growth industry events outlook")
    add("technical", "技術分析", "market technical mood news", "technical events")
    add("risk", "風險分析", "market basics industry macro news mood scenarios", "risk events outlook")
    add("challenge", "反方研究", "market basics industry news macro scenarios", "challenge risk outlook")
    add("full", "完整研究", " ".join(groups), " ".join(topics))
    add("custom", "自訂模式", "market basics news mood technical macro", " ".join(topics))
    return presets


def financial_text(rows):
    lines = ["財報（各指標最多 8 季、5 年），格式為期間 數值 [年增率]，— 代表無可比基期。",
             "年增率按同口徑差額除以上期絕對值計算。年度數值的 * 表示完整四季合計。"]
    series = {}
    for r in rows:
        name = METRICS.get(r["metric"], r["metric"])
        label = name + "／" + r["basis"] + "／" + r["unit"]
        value = fmt(r["value"]).replace(",", "") + ("*" if r.get("aggregated") else "")
        growth = fmt(r["yoy"], "%") if r["yoy"] is not None else "—"
        url = r.get("evidence", {}).get("url") or "未提供連結"
        series.setdefault(label, []).append((f"{r['period']} {value} [{growth}]", url))
    for label, values in series.items():
        lines.append(label)
        if len({url for _, url in values}) == 1:
            lines[-1] += "　" + "、".join(v for v, _ in values) + " " + values[0][1]
        else:
            lines.extend(v + " " + url for v, url in values)
    return "\n".join(lines)


def extras(blocks, facts):
    """Keep derived values and prose, without repeating historical facts and their YoY."""
    names = {METRICS.get(r["metric"], r["metric"]) for r in facts}
    other = []
    for block in blocks:
        headers = block.get("headers", [])
        if headers and headers[0] == "歷史指標":
            continue
        if headers == ["指標", "數值", "期間", "來源"]:
            rows = [row for row in block["rows"] if row[0] not in names and not row[0].endswith(" 同期變動")]
            if not rows:
                continue
            block = dict(block, rows=rows)
        other.append(block)
    return other


def event_text(rows):
    chosen = rows[:8]
    lines = [f"近 90 日共 {len(rows)} 則，依 L3、L2、官方、可信度及影響選錄 {len(chosen)} 則。",
             "發布日 | 事件日 | 等級 | 類型 | 來源 | 來源分級 | 可信度 | 標題 | 連結"]
    for e in chosen:
        lines.append(" | ".join(str(e.get(key) or "未知") for key in
            ("published", "event_date", "level", "kind", "source", "tier", "confidence", "title", "url")))
    for level in ("L3", "L2"):
        omitted = sum(e.get("level") == level for e in rows[8:])
        if omitted:
            lines.append(f"另有 {omitted} 則 {level} 未列入，請先查閱完整報告。")
    return "\n".join(lines)


def mood_text(windows):
    lines = ["期間 | 有效筆數 | 指數 | 狀態 | 樣本可信度 | 正向／中性／負向"]
    for period, w in windows.items():
        count = w["count"]
        value = fmt(w["index"]) if count >= 5 else "—"
        label = w["label"] if count >= 5 else "未評估"
        counts = "／".join(str(w["counts"][k]) for k in ("正向", "中性", "負向"))
        trust = w.get("reliability") or reliability(count)
        lines.append(f"{period} 日 | {count} | {value} | {label} | {trust} | {counts}")
    return "\n".join(lines)


def coverage(report, facts, events, windows):
    """Describe observed coverage, not a numerical quality score."""
    data = report.get("research", {}).get("data", {})
    checks = []

    def check(group, name, ready, detail="", partial=False):
        status = "已取得" if ready else "部分資料" if partial else "缺少"
        checks.append({"group": group, "name": name, "status": status, "detail": detail})

    prices = data.get("prices", [])
    check("market", "歷史股價", bool(prices), f"{len(prices)} 筆")
    blocks = report.get("quality", {}).get("blocks", [])
    check("technical", "技術指標", len(prices) >= 240 and not blocks,
          "；".join(blocks) or "240 日均線需要足夠歷史行情", bool(prices))
    if report["asset"]["type"] == "指數":
        check("basics", "指數點位", bool(prices))
    elif report["asset"]["type"] == "ETF":
        cutoff = report.get("quality", {}).get("date") or report["date"]
        fund = disclosure.view(report["asset"], data.get("fund", {}), cutoff)
        weight = fund.get("disclosed_weight")
        holdings = fund.get("holdings") or []
        check("basics", "追蹤指數", bool(fund.get("index")), fund.get("index") or "")
        check("basics", "成分股", fund["audit"]["complete"],
              f"{len(holdings)} 檔，揭露權重 {fmt(weight, '%')}", bool(holdings))
        sector_weight = sum(fund.get("sectors", {}).values())
        check("basics", "產業權重", fund["audit"]["complete"] and abs(sector_weight-100) <= .000001,
              f"已分類權重 {fmt(sector_weight, '%')}" if sector_weight else "", sector_weight > 0)
        check("basics", "申贖與資金流", (fund.get("flow") or {}).get("estimated_flow") is not None)
        details = (report.get("research", {}).get("ai") or {}).get("fund_details", [])
        for label, pattern in (("基金費用", "費用|費率|管理費|經理費"), ("追蹤誤差", "追蹤誤差")):
            cost = label == "基金費用"
            inputs, asset = data.get("inputs", {}), report["asset"]
            ready = (etf.fee_info(fund, inputs, cutoff, asset["currency"], asset)[1].get("scoreable", False)
                     if cost else bool(etf.benchmark_check(fund, inputs, cutoff, asset["currency"], asset["market"])[0]))
            check("basics", label, ready, "請核對發行商公告",
                  (cost and bool(fund.get("profile", {}).get("management"))) or
                  any(re.search(pattern, item["name"]) for item in details))
    else:
        for kind, expected in (("單季", 8), ("年度", 5)):
            n = len({r["period"] for r in facts if r["metric"] == "revenue" and r["basis"] == kind})
            check("basics", kind + "營收", n >= expected, f"{n} / {expected} 期", n > 0)
        for key, label in (("eps", "EPS"), ("operating_cash_flow", "營業現金流"), ("pe", "本益比")):
            check("basics", label, any(r["metric"] in (key, key + "_ytd") for r in facts) or
                  (key == "pe" and report.get("snapshot", {}).get("pe") is not None))
    check("news", "近期事件", bool(events), f"{len(events)} 則，L2／L3 共 " +
          str(sum(e.get("level") in ("L2", "L3") for e in events)) + " 則")
    for period, w in windows.items():
        n = w["count"]
        trust = w.get("reliability") or reliability(n)
        check("mood", period + " 日情緒", n >= 20 and "低可信度" not in trust, f"{n} 筆，{trust}", n > 0)
    check("macro", "總體經濟", bool(data.get("macro")))
    for i, name in enumerate(("產業趨勢", "供應鏈", "競爭對手"), 6):
        check("industry", name, any(b.get("kind") != "資料限制" for b in schema.topic(report, i+1)["blocks"]))
    check("scenarios", "情境試算", bool(report.get("scenarios")))
    score = report.get("rating", {}).get("coverage", 0)
    check("rating", "評分涵蓋率", score == 100, f"{score}%", score > 0)
    return checks


def indexed_sources(text):
    urls = {}

    def replace(match):
        url = match.group().rstrip("。，、）")
        code = urls.setdefault(url, f"S{len(urls)+1:02}")
        return f"[{code}]" + match.group()[len(url):]

    body = re.sub(r"https?://[^\s|<>]+", replace, text)
    if urls:
        body += "\n\n來源索引\n" + "\n".join(f"[{code}] {url}" for url, code in urls.items())
    return body


def evidence(report):
    data = report.get("research", {}).get("data", {})
    cutoff = report.get("quality", {}).get("date") or report["date"]
    facts = history_rows(availability.known(data, cutoff, report["asset"]["market"]))
    events = ranked_events(report.get("events", []), date.fromisoformat(report["date"]))
    windows = report.get("sentiment", {}).get("windows", {})
    return facts, events, windows, coverage(report, facts, events, windows)
