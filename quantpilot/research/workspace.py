"""Local watchlist and read-only views of existing research snapshots."""

import json
import re
from datetime import date
from functools import lru_cache

from .analysis import financials, latest_facts, technical
from . import etf, valuation, forecast, industry, schema, market
from .instruments import resolve_index
from .cli import save_json
from .report import METRICS
from .sampling import basis, ranked_events, history_rows
from .quality import assess
from .intelligence import prepare_events, sentiment, signals


def symbol(value):
    if not isinstance(value, str):
        raise ValueError("代號格式錯誤")
    code = value.strip().upper().removesuffix(".TW").removesuffix(".US")
    index = resolve_index(code)
    if index:
        return index["symbol"]
    if not re.fullmatch(r"(?:[0-9]{4,6}[A-Z]?|[A-Z][A-Z0-9.\-]{0,14})", code) or ".." in code:
        raise ValueError("請輸入台股、美股或 ETF 代號，例如 2330、0050、NVDA")
    return code


def watchlist(root, change=None):
    path = root / "watchlist.json"
    if path.is_symlink():
        raise ValueError("自選清單路徑無效")
    rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    if not isinstance(rows, list):
        raise ValueError("自選清單格式錯誤")
    rows = list(dict.fromkeys(symbol(item) for item in rows))
    if change is not None:
        code = symbol(change.get("symbol"))
        if change.get("action") == "add":
            if code not in rows:
                rows.append(code)
        elif change.get("action") == "remove":
            rows = [row for row in rows if row != code]
        else:
            raise ValueError("自選清單操作無效")
        save_json(path, rows)
    return rows


def summary(folder):
    path = folder / "report.json"
    if path.is_symlink() or not (folder / "dashboard.html").is_file():
        raise ValueError("報告路徑無效")
    return _summary(path, path.stat().st_mtime_ns)


def series(folder, months, basis):
    path = folder / "report.json"
    if path.is_symlink() or not (folder / "dashboard.html").is_file():
        raise ValueError("報告路徑無效")
    rows, source, index = _history(path, path.stat().st_mtime_ns)
    return market.price_window(rows, months, basis, source, index)


@lru_cache(maxsize=8)
def _history(path, modified):
    report = json.loads(path.read_text(encoding="utf-8"))
    asset = report["asset"]
    if asset["market"] + "-" + asset["symbol"] != path.parent.parent.name:
        raise ValueError("報告代號不符")
    data = report.get("research", {}).get("data", {})
    prices, _, check = assess(asset, data, report.get("errors", []), date.fromisoformat(report["date"]))
    return market.history_only(prices, check), market.evidence(data), asset["type"] == "指數"


@lru_cache(maxsize=128)
def _summary(path, modified):
    """Do not keep the original multi-megabyte JSON or any user drafts in memory."""
    report = json.loads(path.read_text(encoding="utf-8"))
    asset = report["asset"]
    if asset["market"] + "-" + asset["symbol"] != path.parent.parent.name:
        raise ValueError("報告代號不符")
    data = report.get("research", {}).get("data", {})
    snap = report.get("snapshot", {})
    today = date.fromisoformat(report["date"])
    prices, benchmark, check = assess(asset, data, report.get("errors", []), today)
    check["legacy"] = "quality" not in report
    mood = report.get("sentiment", {})
    items = report.get("events", [])
    if check["legacy"] and data.get("events") and not report.get("research", {}).get("ai"):
        items = prepare_events(data["events"], asset=asset)
        mood = sentiment(items, today)
        mood["signals"] = signals(items, [] if check["blocks"] else prices, today)
    window = mood.get("windows", {}).get("30", {})
    count = window.get("count", 0)
    sources = data.get("sources", [])
    events = ranked_events(items, today)
    tech = {}
    sections = report.get("sections", [])
    if len(sections) >= 10:
        for block in schema.section(report, "technical")["blocks"]:
            if block.get("headers") == ["指標", "數值"]:
                tech = dict(block["rows"])
                break
    metrics = {}
    facts = [r for r in data.get("facts", []) if (r.get("filed") or "") <= report["date"]
             and (r.get("period") or "") <= report["date"]]
    for name, r in latest_facts(facts).items():
        if name in METRICS:
            metrics[METRICS[name] + " · " + basis(r)] = [r["value"], r["unit"], r["period"]]
    fund = data.get("fund", {})
    if fund:
        day = (fund.get("holdings_evidence") or {}).get("published")
        for name, key, unit in (("揭露持股", "count", "檔"), ("前五大權重", "top5_weight", "%"),
                                ("持股揭露權重", "disclosed_weight", "%")):
            if fund.get(key) is not None:
                metrics[name] = [fund[key], unit, day]
    outlook = {} if check["blocks"] else next((g for g in report.get("scenarios", []) if g["months"] == 12), {})
    if check["blocks"]:
        tech = {}
    valid = [] if check["blocks"] else prices
    model = report.get("model")
    if model is None:
        if asset["type"] == "指數":
            model = schema.index_model()
        elif asset["type"] == "ETF":
            model = etf.analyse(asset, data, valid, technical(valid), check["date"] or report["date"])
        else:
            model = valuation.stock(asset, data, financials(facts), check, [])
    for m in model["metrics"]:
        metrics[m["name"]] = [m["value"], m["unit"], m["period"]]
    for key, v in model.get("multiples", {}).items():
        if v.get("percentile") is not None:
            metrics[key.upper()+" 歷史百分位"] = [v["percentile"], "%", check["date"]]
    selected = [] if check["blocks"] else report.get("scenarios", [])
    visible = market.history_only(prices, check)
    claims = [b.get("text", "") for b in schema.section(report, "summary")["blocks"]
              if "AI 引用" in b.get("kind", "")] if sections else []
    overview = market.overview(asset, data, visible, check, model, report["date"])
    overview["trend"] = technical(valid).get("state")
    overview["ai"] = claims[:2]
    growth = [{"metric": r["metric"], "basis": r["basis"], "period": r["period"], "value": r["value"],
               "unit": r["unit"], "yoy": r["yoy"], "source": r.get("evidence", {}).get("source")}
              for r in history_rows(facts) if r["metric"] in ("revenue", "eps") and r["basis"] in ("單季", "年度")]
    return {
        "industry": report.get("industry") or industry.analyse(
            asset, data, report.get("research", {}).get("ai"), report["date"]),
        "candles": [[p.get(k) for k in ("date", "open", "high", "low", "close", "volume")]
                    for p in visible[-252:]],
        "overview": overview,
        "growth": growth,
        "flows": report.get("flows") or industry.flow_history([], data.get("institutions"), report["date"]),
        "holdingsSource": (fund.get("holdings_evidence") or {}).get("source"),
        "model": model, "preview": "model" not in report, "rating": report.get("rating", {}),
        "reportVersion": report.get("version", 1), "scoreVersion": snap.get("score_version", "legacy"),
        "holdings": etf.exposures(fund), "performance": report.get("performance", {}),
        "risk": report.get("risk") if "risk" in report else forecast.risk(valid, benchmark),
        "selected": selected, "models": [] if check["blocks"] else report.get("alternatives", selected),
        "name": asset["name"], "type": asset["type"], "currency": asset["currency"],
        "date": report["date"], "quoteDate": check["date"], "price": check["price"] if data else snap.get("price"),
        "quality": check, "moodDetail": {k: mood.get(k) for k in ("windows", "heat", "signals")},
        "coverage": report.get("rating", {}).get("coverage"), "score": snap.get("score"),
        "count": count, "mood": window.get("index") if count >= 5 else None,
        "events": [{"title": e["title"], "level": e.get("level", "L1"), "date": e["published"][:10],
                    "source": e.get("source"), "url": e.get("url"), "tier": e.get("tier"), "mentions": len(e.get("reports") or [e])}
                   for e in events if e.get("level") in ("L2", "L3")],
        "prices": [[p["date"], p["close"]] for p in visible[-270:] if p.get("close") is not None],
        "source": check["sources"][0]["name"] if sources else None,
        "metrics": metrics, "tech": {k: tech.get(k) for k in ("RSI 14", "年化波動率", "歷史最大回撤")},
        "method": outlook.get("method"),
        "bands": {b["case"]: [b.get("low_return"), b.get("high_return")] for b in outlook.get("bands", [])},
        "trends": snap.get("trends", {}), "limitations": len(report.get("errors", [])),
    }
