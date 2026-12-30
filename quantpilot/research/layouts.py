"""Portable, data-free chart layouts. Widget order defines a collision-free flow grid."""
from datetime import date
import json

KINDS = ("price", "volume", "macd", "rsi", "mood", "benchmark")
LIMIT = 12
OPTIONS = dict(price=("price", "close"), volume=("volume", "thousands"),
               macd=("macd", "dif", "signal"), rsi=("rsi", "rsi6", "rsi7", "rsi9", "rsi21", "rsi28", "rsi30"),
               mood=("mood", "count"), benchmark=("benchmark", "relative"))
SLOTS = ("study", "compare", "custom")
FILE = "layouts.json"


def require(ok):
    if not ok:
        raise ValueError("版面版本、圖表或區間無效")


def validate(doc):
    require(isinstance(doc, dict))
    version = doc.get("schemaVersion")
    require(type(version) is int and version in (1, 2, 3))
    if version == 1:
        require(set(doc) == {"schemaVersion", "panels", "range"} and isinstance(doc["panels"], list))
        doc = dict(schemaVersion=2, widgets=[dict(type=p, group="A", width=1, height=1)
                                            for p in doc["panels"]],
                   ranges={"A": doc["range"], "B": doc["range"]}, active="A", window=30)
    require(set(doc) == {"schemaVersion", "widgets", "ranges", "active", "window"})
    require(type(doc["window"]) is int and doc["window"] in (7, 30, 90))
    widgets = doc["widgets"]
    require(isinstance(widgets, list) and 1 <= len(widgets) <= (LIMIT if version == 3 else len(KINDS)))
    seen, scopes = set(), {"A", "B"}
    for w in widgets:
        keys = {"type", "group", "width", "height"}
        if version == 3:
            keys.update(("id", "option"))
        require(isinstance(w, dict) and set(w) == keys)
        kind = w["type"]
        require(kind in KINDS)
        identity = kind
        if version == 3:
            identity = w["id"]
            require(identity == kind or identity in [f"{kind}-{n}" for n in range(2, LIMIT+1)])
            require(w["option"] in OPTIONS[kind])
        require(identity not in seen)
        seen.add(identity)
        require(w["group"] in ("A", "B", identity))
        scopes.add(w["group"])
        require(all(type(w[k]) is int and w[k] in (1, 2) for k in ("width", "height")))
    ranges = doc["ranges"]
    require(isinstance(ranges, dict) and set(ranges) == scopes)
    require(isinstance(doc["active"], str) and doc["active"] in scopes)
    for pair in ranges.values():
        require(isinstance(pair, list) and len(pair) == 2)
        require(all(isinstance(d, str) and date.fromisoformat(d).isoformat() == d for d in pair))
        require(pair[0] <= pair[1])
    return doc


def collection(data):
    require(isinstance(data, dict) and set(data).issubset(SLOTS))
    result = {}
    for slot, item in data.items():
        require(isinstance(item, dict) and set(item) == {"rev", "layout"})
        require(type(item["rev"]) is int and item["rev"] > 0)
        result[slot] = dict(rev=item["rev"], layout=validate(item["layout"]))
    return result


def read(root):
    path = root / FILE
    require(path.resolve() == path)
    if not path.exists():
        return {}
    require(path.stat().st_size <= 65536)
    return collection(json.loads(path.read_text(encoding="utf8")))


def exchange(root, body):
    from .transfer import write_atomic
    from ..api.contracts import Problem

    try:
        if body == {"op": "list"}:
            return dict(items=read(root))
        if body.get("op") == "preview" and set(body) == {"op", "layout"}:
            return dict(layout=validate(body["layout"]))
        require(set(body) == {"op", "slot", "rev", "layout"} and body["op"] == "save")
        slot, rev = body["slot"], body["rev"]
        require(slot in SLOTS and type(rev) is int and rev >= 0)
        layout = validate(body["layout"])
        items = read(root)
        if rev != items.get(slot, {}).get("rev", 0):
            raise Problem("LAYOUT_CONFLICT", "rev")
        items[slot] = dict(rev=rev+1, layout=layout)
        root.mkdir(parents=True, exist_ok=True)
        write_atomic(root / FILE, items)
        return dict(items=items)
    except (ValueError, TypeError, OverflowError):
        raise Problem("INVALID_LAYOUT", "layout") from None
