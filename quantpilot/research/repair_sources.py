"""Conservative daily-bar stitching. Source rows are never interpolated."""
from bisect import bisect_left, bisect_right
from datetime import datetime
from urllib.parse import urlsplit
import math
import re

from ..quant import catalog
from ..quant.catalog import frozen
from . import backtests, data_health, history, market, providers, quality, sessions, standard_import, transfer, transfer_catalog

FIELDS = ("open", "high", "low", "close", "adjusted", "volume")
MAX_PUBLIC = 10


def groups(days, region):
    blocks = []
    for day in sorted(days):
        if not blocks or not sessions.continuous({"date":blocks[-1][-1]}, {"date":day}, region):
            blocks.append([])
        blocks[-1].append(day)
    return blocks


def window(block, prices, ordered, region, ref, cutoff):
    a, b = bisect_left(ordered, block[0]), bisect_right(ordered, block[-1])
    if not a or b == len(ordered) or ordered[b] > cutoff:
        raise ValueError("缺少兩側日線或超出基準日，請核對上市時間、停牌或調整區間")
    left, right = prices[ordered[a-1]], prices[ordered[b]]
    if list(sessions.missing(left["date"], right["date"], region)) != block:
        raise ValueError("缺口延伸至所選區間以外，請自行確認是否擴大範圍")
    for bar in (left, right):
        if not sessions.verified(bar["date"], region) or bar.get("halted"):
            raise ValueError("相鄰日非已確認的正常交易日")
        history.validate(bar)
    actions_clear(ref, left["date"], right["date"])
    factor = catalog.factor(left)
    if not factor or not math.isclose(factor, catalog.factor(right) or 0, rel_tol=1e-5):
        raise ValueError("缺口兩側還原因子缺失或變動")
    return left, right


def actions_clear(ref, first, last):
    actions = ref.get("actions")
    if not isinstance(actions, list) or any(
            not isinstance(a, dict) or not quality.day(a.get("date")) or first < a["date"] <= last
            for a in actions):
        raise ValueError("公司行動未核對或跨越配息、分割，需人工確認")


def stored(root, packet, warnings):
    """Use only same-instrument local reports and checked frozen input objects."""
    folder = root.resolve() / packet["key"]
    for path in sorted(folder.glob("*/report.json"), reverse=True):
        stamp = path.parent.name
        if not re.fullmatch(r"\d{8}T\d{12}Z", stamp) or stamp >= packet["stamp"]:
            continue
        try:
            doc = transfer.load(path)
            cutoff = quality.day((doc.get("quality") or {}).get("date")) or quality.day(doc.get("date"))
            yield stamp, doc["asset"], doc["research"]["data"], cutoff
        except (ValueError, KeyError, OSError, TypeError):
            warnings.append(stamp+" 舊快照無法讀取")
    for item in frozen.versions(root, packet["key"]):
        try:
            with backtests.connection(root) as con:
                doc = frozen.read(con, item["version"])
            yield item["version"], doc["asset"], doc["data"], doc["cutoff"]
        except (ValueError, KeyError, OSError, TypeError):
            warnings.append(item["version"][:12]+" 凍結版校驗失敗")


def local_sources(root, packet, wanted, warnings):
    for version, row in standard_import.versions(root,"prices",packet["key"]):
        if row["date"] not in wanted:
            continue
        if (row["product"]!=packet["asset"]["type"] or row["currency"]!=packet["asset"]["currency"]
                or not row.get("adjusted") or row.get("action_check")!="無事件" or not row.get("url")
                or not row.get("obtained") or row.get("volume_unit") not in ("股","單位") or not row.get("volume")):
            warnings.append(row["date"]+" 匯入日線僅供參考，請核對標的、還原價、成交量單位、來源、取得時間及公司行動")
            continue
        ref = dict(source=row["source"],url=row["url"],obtained=row["obtained"],actions=[],origin=version)
        ref.update({k:row[k] for k in ("file_id","version_id","reviewed") if k in row})
        yield row,ref
    for stamp, asset, data, cutoff in stored(root, packet, warnings):
        try:
            if not cutoff or any(asset[k] != packet["asset"][k] for k in ("market","symbol","type","currency")):
                warnings.append(stamp+" 快照標的、日期或幣別不符")
                continue
            ref = market.evidence(data)
            patched = data.get("gapRepair", {}).get("evidence", {})
            rows = [r for r in data["prices"] if r.get("date") in wanted and r["date"] <= cutoff]
            for row in rows:
                evidence = patched.get(row["date"], dict(ref, origin=stamp))
                yield row, evidence
        except (ValueError, AttributeError, TypeError, KeyError):
            warnings.append(stamp+" 日線內容無法核對")


def file_sources(files, packet, wanted):
    for name, doc in files:
        if (doc.get("format") not in ("quantpilot.repair.v1","quantpilot.exchange.v1")
                or doc.get("key") != packet["key"] or doc.get("currency") != packet["asset"]["currency"]):
            raise ValueError(name+" 格式、標的或幣別不符")
        if doc["format"] == "quantpilot.repair.v1" and doc.get("stamp") != packet["stamp"]:
            raise ValueError(name+" 範本已過期，請重新健檢")
        first, last = data_health.validate_dates(doc.get("start"), doc.get("end"))
        ref, data = doc.get("priceEvidence"), doc.get("data")
        if not isinstance(ref, dict) or not isinstance(data, dict) or not isinstance(data.get("prices"), list):
            raise ValueError(name+" 缺少來源、取得時間、公司行動或日線陣列，請使用補件範本")
        matched = False
        for row in data["prices"]:
            day = quality.day(row.get("date")) if isinstance(row, dict) else None
            if not day or not first <= day <= last or day != row["date"]:
                raise ValueError(name+" 日線日期無效或超出宣告區間")
            if doc["format"] == "quantpilot.repair.v1" and day not in wanted:
                raise ValueError(name+" 含非本次缺漏日，請核對範本")
            if day in wanted:
                matched = True
                if any(row.get(k) is not None for k in FIELDS):
                    yield row, dict(ref, origin=name)
        if not matched:
            raise ValueError(name+" 沒有本次缺漏日期，請另選檔案或重新健檢")


def check(row, ref, left, right, region, now):
    date = row["date"]
    if not sessions.verified(date, region) or row.get("halted") or row.get("unadjusted"):
        raise ValueError("非交易日、停牌或缺少還原價")
    history.validate(row)
    if not quality.positive(row.get("adjusted")) or not math.isclose(
            catalog.factor(row), catalog.factor(left), rel_tol=1e-5):
        raise ValueError("還原因子與相鄰日不符")
    actions_clear(ref, left["date"], right["date"])
    if not all(isinstance(ref.get(k),str) and ref[k].strip() for k in ("source","obtained","url")):
        raise ValueError("缺少來源、原始連結或取得時間")
    link = urlsplit(ref["url"])
    if link.scheme not in ("http", "https") or not link.hostname or link.username or link.password:
        raise ValueError("請核對原始資料連結")
    try:
        obtained = datetime.fromisoformat(ref["obtained"].replace("Z","+00:00"))
    except ValueError as exc:
        raise ValueError("取得時間格式無效") from exc
    if not obtained.tzinfo or not sessions.boundary(date, region) <= obtained <= now:
        raise ValueError("取得時間需含時區且介於當日收盤與現在之間")
    evidence = {k:ref[k] for k in ("source","url","obtained","origin")}
    evidence.update({k:ref[k] for k in ("file_id","version_id","reviewed") if k in ref})
    evidence["actions"] = []
    transfer_catalog.check_text(catalog.encode(evidence))
    return dict(date=date, **{k:row[k] for k in FIELDS}, unadjusted=False), evidence


def public_rows(asset, client, left, right):
    rows, ref = providers.yahoo_prices(dict(asset), client, window=(left["date"],right["date"]))
    by_date = {r["date"]:r for r in rows}
    for bar in (left, right):
        fresh = by_date.get(bar["date"])
        if (not fresh or not math.isclose(fresh["close"], bar["close"], rel_tol=1e-6)
                or not math.isclose(catalog.factor(fresh) or 0, catalog.factor(bar), rel_tol=1e-5)):
            raise ValueError("公開來源的相鄰收盤價或還原因子不符")
    return [(r,dict(ref,origin="Yahoo Finance")) for r in rows if left["date"] < r["date"] < right["date"]]
