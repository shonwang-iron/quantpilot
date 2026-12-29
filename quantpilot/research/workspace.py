"""Local watchlist and read-only views of existing research snapshots."""

import json
import re
from datetime import date
from functools import lru_cache

from .analysis import LABELS, financials, latest_facts, technical
from . import history, holdings, lineage, etf, valuation, forecast, industry, schema, market, risk_panel
from .instruments import resolve_index, benchmark
from . import availability, evaluation, sessions, digest, profiles, technicals, portfolio, simulation, analysis
from .cli import save_json
from .report import METRICS
from .sampling import basis, ranked_events, history_rows
from .quality import assess
from .intelligence import prepare_events, sentiment, signals, timeline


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
    from .standard_import import database
    db = database(folder.parent.parent.resolve())
    return _summary(path, path.stat().st_mtime_ns, db.stat().st_mtime_ns if db.exists() else None)


def _compare(folder, key, exchange):
    if (not re.fullmatch(r"(TW|US)-[A-Z0-9][A-Z0-9.\-]{0,19}", key) or ".." in key
            or key[:2] != exchange or key == folder.parent.name):
        raise ValueError("比較標的代號或市場不符")
    target = folder.parent.parent / key
    if target.resolve() != target or not target.is_dir():
        raise ValueError("找不到比較標的")
    candidates = [p for p in target.iterdir() if re.fullmatch(r"\d{8}T\d{12}Z", p.name)
                  and p.name <= folder.name and (p/"dashboard.html").is_file()
                  and (p/"report.json").is_file() and (p/"report.json").resolve() == p/"report.json"]
    return max(candidates)/"report.json" if candidates else None


def portfolio_view(folder, peers, weights):
    portfolio.check_weights(weights, 1+len(peers))
    members = []
    for key in [folder.parent.name, *peers]:
        path = (folder/"report.json" if not members else _compare(folder, key, folder.parent.name[:2]))
        if not path or path.resolve() != path or not (path.parent/"dashboard.html").is_file():
            raise ValueError(key+" 缺少截至本次研究的有效快照")
        data = history_snapshot(json.loads(path.read_bytes()), key, technical=False)
        if members and data["asof"] > members[0]["asof"]:
            raise ValueError(key+" 報告日期晚於本次研究")
        if not data["end"]:
            raise ValueError(key+" 未通過行情品質檢查，無法試算組合")
        if data["asset"]["type"] == "ETF":
            from .etf_inputs import project
            cutoff = members[0]["end"] if members else data["end"]
            if cutoff <= data["end"]:
                data = project(folder.parent.parent.resolve(), data["asset"], data, cutoff)
        members.append(dict(data, key=key, stamp=path.parent.name))
    from ..quant.catalog import digest
    result = portfolio.analyze(members, weights)
    from . import sessions
    result["calendar"] = sessions.VERSION
    result["inputs"] = [digest([m["key"],m["stamp"],m["rows"],m.get("fund")]) for m in members]
    result["version"] = digest(result)
    return result


def quant_view(report):
    data = report.get("research", {}).get("data", {})
    prices, _, check = assess(report["asset"], data, report.get("errors", []), date.fromisoformat(report["date"]))
    groups = report.get("alternatives", []) if not check["blocks"] else []
    region = report["asset"]["market"]
    preview = report.get("quantVersion", 0) < 2
    if preview and not check["blocks"]:
        groups = analysis.historical_scenarios(prices, region) + simulation.run(prices, market=region)
    indicators = risk_panel.panel(report["asset"], data, prices if not check["blocks"] else [],
                                  report.get("model") or {}, report.get("events", []), check["date"] or report["date"],
                                  check["pe_ok"])
    from . import forecast_lab
    price = prices[-1]["close"] if prices and not check["blocks"] else None
    return dict(forecastLab=forecast_lab.periods(report, groups, check["blocks"], price),
                indicators=indicators, progress=evaluation.progress(groups, check["blocks"]), version=evaluation.VERSION,
                origin=check["date"], preview=preview, ref=market.evidence(data), blocks=check["blocks"],
                history=[(r["date"], r["adjusted"]/prices[-1]["adjusted"]*prices[-1]["close"])
                         for r in prices[-126:]] if not check["blocks"] else [],
                price=prices[-1]["close"] if prices and not check["blocks"] else None,
                historical=[{k: g[k] for k in ("months", "method", "version", "basis", "center", "walk")}
                            for g in groups if "walk" in g],
                simulated=[dict(months=g["months"], version=g["version"], **g["simulation"])
                           for g in groups if "simulation" in g],
                performance=report.get("performance", {}), risks=portfolio.DISCLOSURES)


def series(folder, months, basis, peer="", sector=""):
    path = folder / "report.json"
    if path.is_symlink() or not (folder / "dashboard.html").is_file():
        raise ValueError("報告路徑無效")
    base = _history(path, path.stat().st_mtime_ns)
    asset = base["asset"]
    index = asset["type"] == "指數"
    result = market.price_window(base["rows"], months, basis, base["source"], index)
    result["source"] = base["source"].get("source") or "研究快照日線"
    if index or basis == "adjusted":
        result["technical"] = technicals.window(base["line"], result["rows"])
    selected = []
    errors = []
    for key, role, kind in ((peer, "比較標的", asset["type"]), (sector, "產業指數", "指數")):
        if not key:
            continue
        ref = _compare(folder, key, asset["market"])
        if not ref:
            errors.append(key+" 沒有早於本次研究的快照")
            continue
        other = _history(ref, ref.stat().st_mtime_ns)
        if other["asset"]["type"] != kind or (kind != "指數" and other["asset"]["currency"] != asset["currency"]):
            errors.append(key+" 類型或幣別不符")
            continue
        if not other["rows"]:
            errors.append(key+" 缺少可比較行情")
            continue
        selected.append((role, other))
    result["relative"] = profiles.relative(base, selected, result, errors)
    return result


@lru_cache(maxsize=8)
def _history(path, modified):
    return history_snapshot(json.loads(path.read_text(encoding="utf-8")), path.parent.parent.name)


def history_snapshot(report, key, *, technical=True):
    asset = report["asset"]
    if asset["market"] + "-" + asset["symbol"] != key:
        raise ValueError("報告代號不符")
    data = report.get("research", {}).get("data", {})
    prices, bench, check = assess(asset, data, report.get("errors", []), date.fromisoformat(report["date"]))
    rows = market.history_only(prices, check)
    eligible = availability.known(data, check["date"] or report["date"], asset["market"])
    line = technicals.timeline(rows, report.get("events", []), eligible, asset["market"]) if technical else []
    return dict(asof=report["date"], asset=asset, rows=rows, source=market.evidence(data), line=line, bench=bench,
                fund=data.get("fund", {}),
                inputs=data.get("inputs", {}),
                index=benchmark(asset), benchRef=next((s for s in data.get("sources", [])
                if s.get("series") == "benchmark"), {}), multiples=(report.get("model") or {}).get("multiples", {}),
                end=check["date"] if not check["blocks"] else None)


@lru_cache(maxsize=128)
def _summary(path, modified, import_version=None):
    """Do not keep the original multi-megabyte JSON or any user drafts in memory."""
    report = json.loads(path.read_text(encoding="utf-8"))
    asset = report["asset"]
    if asset["market"] + "-" + asset["symbol"] != path.parent.parent.name:
        raise ValueError("報告代號不符")
    data = report.get("research", {}).get("data", {})
    snap = report.get("snapshot", {})
    today = date.fromisoformat(report["date"])
    prices, benchmark, check = assess(asset, data, report.get("errors", []), today)
    check["history"] = history.details(asset, data, prices)
    check["manifest"] = report.get("manifest")
    check["legacy"] = "quality" not in report
    check["upgrade"] = report.get("quantVersion", 0) < 2
    check["revisions"] = report.get("quality", {}).get("revisions")
    mood = report.get("sentiment", {})
    items = report.get("events", [])
    if check["legacy"] and data.get("events") and not report.get("research", {}).get("ai"):
        items = prepare_events(data["events"], asset=asset)
        mood = sentiment(items, today)
        mood["signals"] = signals(items, [] if check["blocks"] else prices, today)
    rating = dict(report.get("rating", {}))
    if rating.get("items") and not rating.get("labels"):
        rating["labels"] = {k: LABELS.get(k, k) for k in rating["items"]}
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
    cutoff = check["date"] or report["date"]
    if asset["type"] == "ETF":
        from .etf_inputs import project
        data = project(path.parents[2].resolve(), asset, data, cutoff)
    facts = [] if asset["type"] == "ETF" else availability.known(data, cutoff, asset["market"])
    check["factAudit"].update(lineage.audit_summary(asset, data, cutoff))
    check["timing"] = report.get("timing") or availability.windows(items, report["date"], cutoff, asset["market"])
    check["archivedScore"] = report.get("version", 1) < 4
    for name, r in latest_facts(facts).items():
        if name in METRICS:
            metrics[METRICS[name] + " · " + basis(r)] = [r["value"], r["unit"], r["period"]]
    fund = {}
    if asset["type"] == "ETF":
        fund = holdings.view(asset, data.get("fund", {}), cutoff)
        check["holdingsAudit"] = fund["audit"]
    if fund.get("holdings"):
        day = (fund.get("holdings_evidence") or {}).get("published")
        for name, key, unit in (("揭露持股", "count", "檔"), ("前五大權重", "top5_weight", "%"),
                                ("持股揭露權重", "disclosed_weight", "%")):
            if fund.get(key) is not None:
                metrics[name] = [fund[key], unit, day]
    outlook = {} if check["blocks"] else next((g for g in report.get("scenarios", []) if g["months"] == 12), {})
    if check["blocks"]:
        tech = {}
    valid = [] if check["blocks"] else sessions.recent(prices, asset["market"])
    model = report.get("model")
    if model is None or asset["type"] == "ETF" or (check["archivedScore"] and data.get("facts")):
        if asset["type"] == "指數":
            model = schema.index_model()
        elif asset["type"] == "ETF":
            model = etf.analyse(asset, data, valid, technical(valid), check["date"] or report["date"])
        else:
            known = availability.known(data, check["date"] or report["date"], asset["market"])
            model = valuation.stock(asset, dict(data, facts=known), financials(known), check, [])
    for m in model["metrics"]:
        metrics[m["name"]] = [m["value"], m["unit"], m["period"]]
    for key, v in model.get("multiples", {}).items():
        if v.get("percentile") is not None:
            metrics[key.upper()+" 歷史百分位"] = [v["percentile"], "%", check["date"]]
    for group in report.get("alternatives", []) + report.get("scenarios", []):
        group.pop("walk", None)
        group.pop("simulation", None)
    for series in report.get("performance", {}).get("stats", []):
        series.pop("points", None)
    selected = [] if check["blocks"] else report.get("scenarios", [])
    visible = market.history_only(prices, check)
    claims = [b.get("text", "") for b in schema.section(report, "summary")["blocks"]
              if "AI 引用" in b.get("kind", "")] if sections else []
    from .report import chart_context
    overview = market.overview(asset, data, visible, check, model, report["date"])
    overview["trend"] = technical(valid).get("state")
    overview["ai"] = claims[:2]
    growth = [{"metric": r["metric"], "basis": r["basis"], "period": r["period"], "value": r["value"],
               "unit": r["unit"], "yoy": r["yoy"], "source": r.get("evidence", {}).get("source")}
              for r in history_rows(facts) if r["metric"] in ("revenue", "eps") and r["basis"] in ("單季", "年度")]
    return {
        "industry": industry.analyse(asset, data, report.get("research", {}).get("ai"), cutoff),
        "candles": [[p.get(k) for k in ("date", "open", "high", "low", "close", "volume")]
                    for p in visible[-252:]],
        "overview": overview,
        "chartContext": report.get("chartContext") or chart_context(
            data, report.get("research", {}).get("ai"), report["date"], bool(check["blocks"])),
        "profile": profiles.profile(asset, data, facts, valid, cutoff),
        "growth": growth,
        "flows": report.get("flows") or industry.flow_history([], data.get("institutions"), report["date"]),
        "holdingsSource": (fund.get("holdings_evidence") or {}).get("source"),
        "model": model, "preview": "model" not in report, "rating": rating,
        "reportVersion": report.get("version", 1), "scoreVersion": snap.get("score_version", "legacy"),
        "holdings": fund.get("audit", {}).get("weights", {}), "performance": report.get("performance", {}),
        "risk": report.get("risk") if "risk" in report else forecast.risk(valid, benchmark, asset["market"]),
        "selected": selected, "models": [] if check["blocks"] else report.get("alternatives", selected),
        "name": asset["name"], "type": asset["type"], "currency": asset["currency"],
        "date": report["date"], "quoteDate": check["date"], "price": check["price"] if data else snap.get("price"),
        "quality": check, "scoreReview": report.get("score_review", {}),
        "moodDetail": dict({k: mood.get(k) for k in ("windows", "heat", "signals", "method")},
                           timeline=mood.get("timeline") or timeline(items, today),
                           events=[dict(title=e["title"], date=e["published"][:10], url=e.get("url"),
                                        source=e.get("source"), level=e.get("level", "L1"), status=digest.status(e),
                                        direction=e.get("sentiment") or "未評估", method=e.get("method"),
                                        category=digest.category(e), timing=sessions.event_time(e, asset["market"]),
                                        first=e.get("first_obtained") or e.get("obtained"), signalAt=availability.available(e, asset["market"]),
                                        actual=e.get("event_date"), priced=digest.pricing(e), kind=e.get("kind"),
                                        score=e.get("score")) for e in events]),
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
