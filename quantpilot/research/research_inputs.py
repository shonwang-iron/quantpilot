"""Optional sourced assumptions and point-in-time constituent snapshots."""

import json
import math
import re
from datetime import date
from urllib.parse import urlsplit

from . import holdings as disclosure
from .quality import day, positive

LIMITS = {"growth_pct": (-90, 100), "forward_eps": (0, 1e7), "fcfe_per_share": (0, 1e7),
          "discount_pct": (0.1, 100), "terminal_pct": (-20, 20), "expense_pct": (0, 100)}


def read(path, key, cutoff, currency):
    if path.resolve() != path or path.stat().st_size > 2_000_000:
        raise ValueError("補充資料路徑或大小不符")
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
    return validate(obj, key, cutoff, currency)


def validate(obj, key, cutoff, currency):
    if not isinstance(obj, dict) or obj.get("key") != key or obj.get("currency") != currency:
        raise ValueError("補充資料標的或幣別不符")
    url = urlsplit(obj.get("url", ""))
    if url.scheme != "https" or not url.hostname or not day(obj.get("date")) or obj["date"] > cutoff:
        raise ValueError("補充資料需附 HTTPS 來源及有效日期")
    for k, (low, high) in LIMITS.items():
        v = obj.get(k)
        if k in obj and (type(v) not in (int, float) or not math.isfinite(v) or not low <= v <= high):
            raise ValueError("補充資料超出範圍 " + k)
    if obj.get("discount_pct", 10) <= obj.get("terminal_pct", 2):
        raise ValueError("折現率須高於終值成長率")
    rows = obj.get("tracking", [])
    if not isinstance(rows, list) or (rows and (not obj.get("benchmark") or obj.get("basis") != "total_return")):
        raise ValueError("追蹤資料需提供標的指數及含息口徑")
    if rows and (obj.get("benchmark_currency") not in (None, currency)
                 or obj.get("benchmark_basis") not in (None, "total_return")
                 or ("benchmark_url" in obj and not disclosure.https(obj["benchmark_url"]))):
        raise ValueError("追蹤指數幣別或含息口徑不符")
    for r in rows:
        if (not isinstance(r, dict) or not day(r.get("date")) or r["date"] > obj["date"]
                or not positive(r.get("index")) or not positive(r.get("nav"))):
            raise ValueError("淨值與指數必須為同日正值")
    # Each optional level series belongs to this one research snapshot and source.
    levels = obj.get("return_levels", {})
    sector = obj.get("sector_index")
    if not isinstance(levels, dict) or len(levels) > 10:
        raise ValueError("含息序列需按標的代號提供，最多十組")
    if sector is not None and (not isinstance(sector, dict) or not isinstance(sector.get("name"), str)
                               or not 0 < len(sector["name"].strip()) <= 80):
        raise ValueError("請提供產業指數名稱")
    if levels or sector:
        expected = "TWD" if key.startswith("TW-") else "USD"
        if obj.get("return_currency") != expected:
            raise ValueError("比較序列須提供相同市場幣別")
        for series in [*levels.values(), *([sector.get("close")] if sector else [])]:
            if (not isinstance(series, dict) or not 2 <= len(series) <= 3000 or
                    any(day(d) != d or d > obj["date"] or not positive(v) for d, v in series.items())):
                raise ValueError("比較序列需為日期與正數的對照表，且不得晚於資料日")
    obj["evidence"] = dict(source="使用者補充資料，待核實", published=obj["date"], url=obj["url"], official=False)
    return obj


def attach(root, asset, data, errors):
    from .quality import assess
    key = asset["market"]+"-"+asset["symbol"]
    cutoff = assess(asset, data)[2]["date"] or date.today().isoformat()
    fund = data.get("fund", {})
    if (fund.get("holdings_evidence") or {}).get("supplemental"):
        for key_field in ("count", "top5_weight", "disclosed_weight", "sectors", "holdings", "holdings_evidence"):
            fund.pop(key_field, None)
    data.pop("components", None)
    data.pop("inputs", None)
    path = root/key/"inputs.json"
    if path.exists():
        try:
            inputs = read(path, key, cutoff, asset["currency"])
            if asset["type"] == "指數":
                if (not inputs.get("return_levels") and not inputs.get("sector_index") and
                        (inputs["date"] != cutoff or not any(positive(inputs.get(k)) for k in ("pe", "pb")))):
                    raise ValueError("指數估值需附同日正值 PE 或 PB")
                inputs = {k: inputs[k] for k in ("date", "url", "evidence", "pe", "pb",
                          "return_levels", "sector_index", "return_currency") if k in inputs}
            if "holdings" in inputs:
                from . import issuers, funds
                holdings, ref = issuers.supplemental(asset, inputs)
                data.setdefault("fund", {}).update(funds.concentration(holdings), holdings_evidence=ref)
            data["inputs"] = inputs
        except (ValueError, TypeError, OSError, AttributeError) as exc:
            errors.append("補充資料：" + str(exc))
    fund = data.get("fund", {})
    if asset["type"] != "ETF":
        return
    audit = disclosure.check(asset, fund, cutoff)
    if not audit["complete"]:
        return
    components = []
    for symbol, weight in audit["weights"].items():
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}", symbol) or ".." in symbol:
            continue
        state_path = root/(asset["market"]+"-"+symbol)/"state.json"
        if not state_path.is_file() or state_path.resolve() != state_path:
            continue
        try:
            snap = json.loads(state_path.read_text(encoding="utf-8"))["latest"]
            if (snap["price_date"] == cutoff and snap.get("type") == "股票" and snap.get("currency") == asset["currency"]
                    and day(snap.get("date")) and snap["date"] <= cutoff):
                components.append(dict(symbol=symbol, weight=weight, forecasts=snap.get("price_forecasts", {}),
                                       earnings=snap.get("earnings"), date=cutoff, issued=snap["date"]))
        except (ValueError, KeyError, TypeError, OSError):
            continue
    data["components"] = components
