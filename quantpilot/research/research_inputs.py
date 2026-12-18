"""Optional sourced assumptions and point-in-time constituent snapshots."""

import json
import math
import re
from datetime import date
from urllib.parse import urlsplit

from .etf import exposures
from .quality import day, positive

LIMITS = {"growth_pct": (-90, 100), "forward_eps": (0, 1e7), "fcfe_per_share": (0, 1e7),
          "discount_pct": (0.1, 100), "terminal_pct": (-20, 20), "expense_pct": (0, 100)}


def read(path, key, cutoff, currency):
    if path.resolve() != path or path.stat().st_size > 2_000_000:
        raise ValueError("補充資料路徑或大小不符")
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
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
    for r in rows:
        if (not isinstance(r, dict) or not day(r.get("date")) or r["date"] > obj["date"]
                or not positive(r.get("index")) or not positive(r.get("nav"))):
            raise ValueError("淨值與指數必須為同日正值")
    obj["evidence"] = dict(source="使用者補充資料，待核實", published=obj["date"], url=obj["url"], official=False)
    return obj


def attach(root, asset, data, errors):
    from .quality import assess
    key = asset["market"]+"-"+asset["symbol"]
    cutoff = assess(asset, data)[2]["date"] or date.today().isoformat()
    data.pop("components", None)
    data.pop("inputs", None)
    if asset["type"] == "指數":
        return
    path = root/key/"inputs.json"
    if path.exists():
        try:
            data["inputs"] = read(path, key, cutoff, asset["currency"])
        except (ValueError, TypeError, OSError, AttributeError) as exc:
            errors.append("補充資料：" + str(exc))
    fund = data.get("fund", {})
    if asset["type"] != "ETF" or fund.get("holdings_evidence", {}).get("published") != cutoff:
        return
    components = []
    for symbol, weight in exposures(fund).items():
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,19}", symbol) or ".." in symbol:
            continue
        state_path = root/(asset["market"]+"-"+symbol)/"state.json"
        if not state_path.is_file() or state_path.resolve() != state_path:
            continue
        try:
            snap = json.loads(state_path.read_text(encoding="utf-8"))["latest"]
            if snap["price_date"] == cutoff and snap.get("type") == "股票" and snap.get("currency") == asset["currency"]:
                components.append(dict(symbol=symbol, weight=weight, forecasts=snap["price_forecasts"]))
        except (ValueError, KeyError, TypeError, OSError):
            continue
    data["components"] = components
