"""Preview local data gaps without changing a saved report or running an external service."""
import json
from datetime import date, timedelta
from pathlib import Path
import tempfile

from ..quant import catalog
from ..quant.catalog import frozen
from . import availability, etf, holdings, industry, market, quality, refresh, research_inputs, sessions


def template(asset, fund, cutoff):
    key = asset["market"]+"-"+asset["symbol"]
    if asset["type"] == "ETF":
        dates, cursor = [], date.fromisoformat(cutoff)
        for _ in range(130):
            if sessions.trading(cursor, asset["market"]):
                dates.append(cursor.isoformat())
            if len(dates) == 61:
                break
            cursor -= timedelta(days=1)
        return dict(key=key, currency=asset["currency"], date=cutoff, url="", expense_pct=None,
                    expense_effective="", benchmark=fund.get("index") or "", basis="total_return",
                    benchmark_currency=asset["currency"], benchmark_basis="total_return", benchmark_url="",
                    tracking=[dict(date=d, nav=None, index=None) for d in reversed(dates)])
    end = date.fromisoformat(cutoff)
    end = date(end.year, 1+3*((end.month-1)//3), 1)-timedelta(days=1)
    series = []
    for _ in range(3):
        series.insert(0, dict(period=end.isoformat(), value=None, unit="%", basis="revenue_yoy",
                              source="", date="", url=""))
        end = end.replace(month=end.month-2, day=1)-timedelta(days=1)
    return dict(key=key, sector=asset.get("sector") or "", series=series, indicators=[], nodes=[],
                peers=[], impacts=[], outlook=[])


def parse(text, key, asset, cutoff, fund):
    if not isinstance(text, str):
        raise ValueError("請貼入 JSON 文字")
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("JSON 欄位名稱重複")
        return dict(pairs)
    doc = json.loads(text, object_pairs_hook=unique)
    encoded = json.dumps(doc, indent=2, ensure_ascii=False, allow_nan=False).encode()
    is_fund = asset["type"] == "ETF"
    if len(encoded) > (2_000_000 if is_fund else 500_000):
        raise ValueError("匯入資料超出大小限制")
    if is_fund:
        if not isinstance(doc, dict) or not industry.safe_url(doc.get("url")):
            raise ValueError("請填寫基金 HTTPS 來源")
        if set(doc) - {"key", "currency", "url", "date", "expense_pct", "expense_effective",
                       "benchmark", "basis", "benchmark_currency", "benchmark_basis", "benchmark_url",
                       "tracking", "return_currency", "return_levels", "sector_index", "holdings",
                       "issuer"}:
            raise ValueError("ETF 含未支援欄位，請確認範本")
        checked = research_inputs.validate(dict(doc), key, cutoff, asset["currency"])
        if "expense_pct" in doc and (not quality.day(doc.get("expense_effective"))
                                     or doc["expense_effective"] > cutoff):
            raise ValueError("費用需附有效且不晚於基準日的生效日")
        if "expense_pct" not in doc and not doc.get("tracking"):
            raise ValueError("請補上年度總費用率或含息追蹤資料")
        if doc.get("tracking"):
            stats, reason = etf.benchmark_check(fund, checked, cutoff, asset["currency"], asset["market"])
            if not stats or not industry.safe_url(doc.get("benchmark_url")):
                raise ValueError("請核對指數來源及配對資料。" + reason)
        if "holdings" in doc:
            from . import issuers
            issuers.supplemental(asset, checked)
    else:
        checked = industry.validate(doc, key, cutoff)
        for row in checked.get("peers", []):
            if not quality.day(row["period"]) or row["period"] > row["date"]:
                raise ValueError("同業觀測日需為有效日期且不可晚於發布日")
    return checked, encoded


def gaps(asset, data, doc, cutoff):
    region = asset["market"]
    prices = quality.clean(data.get("prices", []), cutoff)[0]
    tail = sessions.recent(prices, region)
    tail = tail[next((i for i, r in enumerate(tail) if quality.positive(r.get("open"))), len(tail)):]
    missing_open = any(not quality.positive(row.get("open")) for row in tail)
    price_ok = (len(tail) >= 2 and not missing_open and tail[-1]["date"] == cutoff and
                asset["type"] != "指數" and quality.positive(tail[-2].get("volume")))
    rows = []
    def add(name, ok, detail, affected):
        rows.append(dict(name=name, ready=bool(ok), detail=detail, affected=affected))
    add("開收盤與前期量", price_ok, f"末段連續 {len(tail)} 日，須核對原始價與前期量",
        "1 買進持有、2 定期定額、4 均線交叉")
    ref = market.evidence(data)
    actions = ref.get("actions")
    unpaid = sum(1 for a in actions or [] if a.get("kind") == "dividends" and not a.get("payment_date"))
    add("公司行動", isinstance(actions, list) and not unpaid,
        f"{unpaid} 筆缺入帳日，僅列應收" if unpaid else "已附事件清單" if isinstance(actions, list) else "缺少事件清單",
        "3 股息再投入、含息核對")
    if asset["type"] == "ETF":
        fund = data.get("fund", {})
        held = holdings.check(asset, fund, cutoff)
        add("同日持股", held["complete"], held["reason"] or held["use"], "穿透曝險、集中度")
        fee, evidence = etf.fee_info(fund, doc, cutoff, asset["currency"], asset)
        add("總費用率", evidence.get("scoreable"), "缺費用率與生效日" if fee is None else
            f"{fee:g}% · " + ("已核對發行商" if evidence["scoreable"] else "本機描述，待核實"), "費用評分")
        stats, reason = etf.benchmark_check(fund, doc, cutoff, asset["currency"], region)
        add("含息追蹤", stats, reason, "含息基準比較、追蹤誤差")
    else:
        series = industry.available_series(doc.get("series", []), cutoff, region)
        add("產業營收年增率", industry.recent_quarters(series, cutoff),
            f"可用 {len(series)} 季，需近期連續三季", "產業週期、產業事件研究")
        add("產業歷史", doc.get("indicators") or doc.get("peers") or doc.get("impacts") or doc.get("nodes"),
            "、".join(f"{label} {len(doc.get(group, []))}" for label, group in
                      (("指標","indicators"), ("關係","nodes"), ("同業","peers"), ("事件","impacts"))),
            "供需、供應鏈與競爭分析")
        facts = availability.known(data, cutoff, region)
        add("可用財務事實", facts, f"{len(facts)} 筆，仍須核對因子所需期間", "9 成長、10 估值")
    return rows


def ledger_example(asset, data, cutoff):
    # A small historical smoke test only. No claimed brokerage terms.
    prices = quality.clean(data.get("prices", []), cutoff)[0]
    tail = sessions.recent(prices, asset["market"])[-5:]
    if (len(tail) < 2 or tail[-1]["date"] != cutoff or asset["type"] == "指數"
            or any(not quality.positive(r.get("open")) for r in tail)):
        return None
    start = tail[0]["date"]
    rule = dict(market=asset["market"], product=asset["type"], effective=start, lot=1, settlement=0,
                participation_pct=1, rounding="half_up", slippage_bps=0,
                buy_bps=0, sell_bps=0, buy_minimum=0, sell_minimum=0, buy_tax_bps=0, sell_tax_bps=0)
    return dict(key=asset["market"]+"-"+asset["symbol"], start=start, end=cutoff,
                orders=[dict(signal=start, side="buy", qty=1, ttl=1, reason="離線測試一股，零成本假設")],
                settings=dict(research_only=True, price_basis="raw", initial=100000, decimals=2,
                              monthly=0, day=1, liquidate=False, rules=[rule]))


def local_bytes(path, limit):
    if path.resolve() != path or path.is_symlink() or (path.exists() and path.stat().st_size > limit):
        raise ValueError("補充資料路徑或大小無效")
    return path.read_bytes() if path.exists() else b""


def exchange(root, request, *, packet_only=False, include_report_date=False):
    key, stamp, op = (request.get(k) for k in ("key", "stamp", "op"))
    if not all(isinstance(v, str) for v in (key, stamp)) or op not in ("inspect", "preview", "save", "freeze"):
        raise ValueError("請指定最新研究與操作")
    report_path = refresh.snapshot_path(root, key, stamp)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    asset, data = report.get("asset"), (report.get("research") or {}).get("data")
    if not isinstance(asset, dict) or not isinstance(data, dict):
        raise ValueError("舊快照缺少原始研究資料，請先重新研究")
    if asset["market"]+"-"+asset["symbol"] != key:
        raise ValueError("快照與標的不符")
    cutoff = quality.day(report.get("quality", {}).get("date")) or quality.day(report.get("date"))
    if not cutoff:
        raise ValueError("尚無有效研究基準日期")
    is_fund = asset["type"] == "ETF"
    kind = "inputs" if is_fund else "industry"
    folder = report_path.parent.parent
    path = folder/(kind+".json")
    limit = 2_000_000 if is_fund else 500_000
    raw = local_bytes(path, limit)
    old = raw.decode("utf-8-sig")
    fund = data.get("fund", {})
    current = data.get(kind, {}) or {}
    warning = ""
    if old:
        try:
            current = parse(old, key, asset, cutoff, fund)[0]
        except (TypeError, ValueError, AttributeError) as exc:
            warning = "本機檔案未採用，保留快照版本。" + str(exc)
    doc = dict(current)
    doc.pop("evidence", None)
    version = catalog.digest([stamp, catalog.digest(report), old, sessions.VERSION])
    result = dict(version=version, cutoff=cutoff, kind=kind, warning=warning, rows=gaps(asset, data, current, cutoff))
    if op == "inspect" and not packet_only:
        return dict(result, template=template(asset, fund, cutoff),
                    content=old or (json.dumps(doc, ensure_ascii=False, indent=2) if doc else ""),
                    example=ledger_example(asset, data, cutoff), versions=frozen.versions(root, key))
    if not packet_only and request.get("version") != version:
        raise ValueError("快照或補充檔案已變動，請保留草稿並重新載入")
    if op == "freeze" or packet_only:
        packet = dict(key=key, stamp=stamp, asset=asset, cutoff=cutoff, calendar=sessions.VERSION,
                      manifest=report.get("manifest"), data=dict(data, **{kind: current}),
                      checks=result["rows"], warning=warning)
        if report.get("quality", {}).get("blocks"):
            packet["qualityBlocks"] = report["quality"]["blocks"]
        if issues := quality.price_issues(packet):
            packet["qualityIssues"] = issues
        if packet_only:
            if include_report_date:
                packet["reportDate"] = quality.day(report.get("date"))
            return packet
        return dict(result, frozen=frozen.remember(root, packet))
    candidate, encoded = parse(request.get("content"), key, asset, cutoff, fund)
    approval = catalog.digest([version, candidate])
    changes = [k for k in sorted(set(current) | set(candidate))
               if k != "evidence" and current.get(k) != candidate.get(k)]
    after = gaps(asset, data, candidate, cutoff)
    if op == "preview":
        return dict(result, approval=approval, changes=changes, after=after,
                    removed=sorted(set(current)-set(candidate)-{"evidence"}))
    if request.get("approval") != approval:
        raise ValueError("內容已變動，請重新預覽")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
        pending = Path(tmp.name)
        tmp.write(encoded)
    try:
        refresh.snapshot_path(root, key, stamp)
        if raw != local_bytes(path, limit):
            raise ValueError("檔案已修改，請重新載入")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)
    return dict(saved=True)
