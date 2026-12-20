"""One public adapter per retry. Only a successful refresh creates a new snapshot."""

import re
from pathlib import Path

from . import funds, providers as p
from .quality import CAPITAL, SOURCES, available, event_provider, fact_provider


def snapshot_path(root, key, stamp):
    if not re.fullmatch(r"(TW|US)-[A-Z0-9][A-Z0-9.\-]{0,19}", key) or ".." in key or not re.fullmatch(
            r"\d{8}T\d{12}Z", stamp):
        raise ValueError("研究快照代碼無效")
    folder = Path(root).resolve() / key / stamp
    path = folder / "report.json"
    if path.resolve() != path or not path.is_file():
        raise ValueError("找不到研究快照")
    if any(d.name > stamp and re.fullmatch(r"\d{8}T\d{12}Z", d.name)
           and (d / "report.json").is_file() and (d / "dashboard.html").is_file()
           for d in folder.parent.iterdir()):
        raise ValueError("已有較新的研究，請重新整理後再試")
    return path


def replace_source(data, name, evidence):
    def belongs(s):
        if name in ("multiples", "profile", "monthly"):
            return s.get("kind") == {"multiples": "歷史估值", "profile": "基金概況", "monthly": "月營收"}[name]
        if name == "quote":
            return s.get("title") == "上市證券日成交資訊"
        if name == "holdings":
            return s.get("kind") == "基金持股"
        if s.get("kind") != "價格" or "日線" not in s.get("title", ""):
            return False
        if s.get("series"):
            if s["series"] == "backfill":
                return name == "history"
            return s["series"] == name
        return ("%5E" in s.get("url", "").upper()) == (name == "benchmark")
    data["sources"] = [s for s in data.get("sources", []) if not belongs(s)] + [evidence]


def fetch(asset, data, client, key):
    if key not in available(asset):
        raise ValueError("此標的不支援指定來源")
    if key == "quote":
        data["quote"], source = p.tw_latest(asset, client)
        if not data["quote"].get("price") or not data["quote"].get("date"):
            raise ValueError("未取得有效交易所收盤")
        replace_source(data, key, source)
        data.pop("alignment", None)
    elif key in CAPITAL:
        from . import capital
        end = (data.get("quote") or {}).get("date") or max((r["date"] for r in data.get("prices", [])), default=None)
        if not end:
            raise ValueError("請先取得行情日期")
        label = CAPITAL[key]
        series = capital.fetch(client, asset["symbol"], label, end)
        data.setdefault("capital", {})[label] = series
        data["sources"] = [r for r in data.get("sources", []) if not (
            r.get("kind") == "籌碼" and r.get("title") == label)] + [series["evidence"]]
    elif key == "institutions":
        data[key] = p.tw_institutions(asset, client, (data.get("quote") or {}).get("date"))
        if not (data[key] or {}).get("net_shares"):
            raise ValueError("請先取得當日收盤日期與法人資料")
    elif key in ("history", "benchmark"):
        target = asset if key == "history" else p.benchmark(asset)
        rows, source = p.yahoo_prices(target, client)
        if not rows:
            raise ValueError("查無日線，保留原快照")
        source["series"] = key
        data["prices" if key == "history" else key] = rows
        replace_source(data, key, source)
        if key == "history":
            data["intraday"] = source.get("intraday")
            data.pop("alignment", None)
            p.reconcile_history(asset, data, client)
    elif key in ("tw", "finmind", "sec", "news", "reddit", "filings"):
        function = {"tw": p.tw_fundamentals, "finmind": p.tw_history_financials, "sec": p.sec_fundamentals,
                    "news": p.news_rss, "reddit": p.reddit, "filings": p.sec_filings}[key]
        rows = function(asset, client)
        if not rows:
            raise ValueError("未取得可用資料，保留原快照")
        field, provider = ("events", event_provider) if key in ("news", "reddit", "filings") else ("facts", fact_provider)
        data[field] = [r for r in data.get(field, []) if provider(r) != key] + rows
    elif key == "macro":
        updates = p.macro_data(client)
        if not updates:
            raise ValueError("未取得總體資料")
        data[key] = {**data.get(key, {}), **updates}
    elif key in ("multiples", "monthly"):
        fetch = p.tw_monthly if key == "monthly" else p.tw_multiples
        data[key], source = fetch(asset, client)
        if not data[key]:
            raise ValueError("重試未取得資料，保留原快照")
        replace_source(data, key, source)
    elif key == "profile":
        if asset["market"] == "US":
            profile = funds.ivv_profile(client)
            data.setdefault("fund", {})["index"] = profile["index"]
        else:
            profile = funds.yuanta_profile(client, asset["symbol"])
        data.setdefault("fund", {})["profile"] = profile
        replace_source(data, key, profile["evidence"])
    elif key == "flow":
        data.setdefault("fund", {})["flow"] = funds.yuanta_flow(client, asset["symbol"])
    elif key == "holdings":
        old = data.setdefault("fund", {})
        if asset["market"] == "TW":
            rows, source = funds.yuanta_holdings(client, asset["symbol"])
            sectors = {r["symbol"]: r.get("sector") for r in old.get("holdings", [])}
            for row in rows:
                row["sector"] = sectors.get(row["symbol"])
        elif asset["symbol"] == "IVV":
            rows, source = funds.ivv_holdings(client)
        else:
            rows, source = funds.spdr_holdings(asset["symbol"], client)
        if not rows:
            raise ValueError("未取得持股，保留原快照")
        old.update(funds.concentration(rows), holdings_evidence=source)
        replace_source(data, key, source)
    data["retry"] = {"id": key, "name": SOURCES[key][0], "obtained": p.utcnow()}
