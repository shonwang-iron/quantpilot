"""User-reviewed local extracts. Source format is independent of research snapshots."""
from collections import defaultdict
from datetime import date
import re
from urllib.parse import urlsplit

from . import availability, import_schema, providers

TW = "tw_monthly"
US = "sec_annual"
TITLES = {TW: "台股月營收 · TWSE", US: "美股年營收 · SEC 10-K"}
TW_URL = providers.TW_API + "opendata/t187ap05_L"
TAGS = providers.SEC_TAGS["revenue"]


def fields(feed):
    items = {f["key"]: f for f in import_schema.fields("facts")}
    for key in ("source", "reviewed"):
        del items[key]
    for key in ("url", "file_id", "version_id", "available_at", "obtained"):
        items[key]["rule"] = "必填"
    for key, value in (("market", "TW" if feed == TW else "US"),
                       ("metric", "monthly_revenue" if feed == TW else "revenue")):
        items[key].update(rule="選填", unit="範本固定為 " + value, example=value)
    items["url"]["unit"] = "原件 HTTPS 網址，限對應來源"
    items["symbol"]["example"] = "2330" if feed == TW else "DEMO"
    if feed == TW:
        del items["start"]
        items["symbol"]["aliases"].append("公司代號")
        items["period"].update(unit="YYYY-MM 或民國年月", example="11404")
        items["period"]["aliases"].append("資料年月")
        items["value"]["aliases"].append("營業收入-當月營收")
        items["unit"].update(unit="當月營收，新台幣千元", example="千元")
        items["url"]["example"] = TW_URL
    else:
        items["start"].update(rule="必填", unit="完整會計年度起日 YYYY-MM-DD", example="2024-01-01")
        items["period"].update(unit="會計年度末日 YYYY-MM-DD", example="2024-12-31")
        items["period"]["aliases"].append("end")
        items["value"]["aliases"].append("val")
        items["unit"].update(unit="全年營收，美元", example="USD")
        items["file_id"].update(unit="SEC 申報編號 accn", example="0000000000-25-000001")
        items["file_id"]["aliases"].append("accn")
        items["url"]["example"] = "https://www.sec.gov/Archives/edgar/data/123/000000000025000001/"
        items["end_year"] = dict(key="end_year", label="期末年份", aliases=["end_year", "期末年份"],
                                 rule="選填", unit="缺口表對照年度，須和期末日相符", example="2024")
        items["form"] = dict(key="form", label="申報表", aliases=["form", "申報表"],
                             rule="必填", unit="原件 10-K，更正 10-K/A", example="10-K")
        items["tag"] = dict(key="tag", label="營收標籤", aliases=["tag", "營收標籤"],
                            rule="必填", unit="us-gaap · " + "、".join(TAGS), example="Revenues")
    return list(items.values())


def normalize(feed, raw, now):
    tw = feed == TW
    market = "TW" if tw else "US"
    fixed = dict(market=market, metric="monthly_revenue" if tw else "revenue",
                 source=TITLES[feed], reviewed=True)
    values = dict(raw, **fixed)
    month = str(raw.get("period", "")).strip()
    if tw and re.fullmatch("[0-9]{5}", month):
        values["period"] = str(int(month[:3]) + 1911) + "-" + month[3:]
    row, errors = import_schema.normalize("facts", values, now)
    row["disclosure"] = dict(feed=feed, rightsConfirmed=True)
    for key in ("market", "metric"):
        if raw.get(key, fixed[key]) != fixed[key]:
            errors[key] = "請核對所選申報範本，此欄須為 " + fixed[key]
    if not re.fullmatch(r"[0-9]{4,6}" if tw else r"[A-Z][A-Z0-9.-]{0,19}", row.get("symbol", "")):
        errors["symbol"] = "請核對所選市場的股票代號"
    if row.get("unit") != ("千元" if tw else "USD"):
        errors["unit"] = "台股月營收請填千元" if tw else "美股全年營收請填 USD"
    if row.get("value", 0) < 0:
        errors["value"] = "負營收請另行核對，這個範本只收非負值"
    url = row.get("url") if "url" not in errors else None
    if tw:
        if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", row.get("period", "")):
            errors["period"] = "請提供單月資料年月，例如 11404 或 2025-04"
        if url and url != TW_URL:
            errors["url"] = "月營收原件請填 " + TW_URL
    else:
        form, tag = (str(raw.get(k, "")).strip() for k in ("form", "tag"))
        row.update(form=form, tag=tag)
        row["disclosure"].update(form=form, tag=tag)
        if form != ("10-K/A" if row.get("revised_at") else "10-K"):
            errors["form"] = "10-K/A 必填修訂時間，10-K 請留空修訂時間"
        if tag not in TAGS:
            errors["tag"] = "請核對 us-gaap 營收標籤"
        accn = row.get("file_id", "")
        if not re.fullmatch("[0-9]{10}-[0-9]{2}-[0-9]{6}", accn):
            errors["file_id"] = "申報編號格式應為 0000000000-00-000000"
        elif url:
            parts = urlsplit(url)
            path = r"/Archives/edgar/data/[0-9]+/" + accn.replace("-", "") + r"/[A-Za-z0-9_.-]*"
            if (parts.netloc != "www.sec.gov" or parts.query or parts.fragment
                    or not re.fullmatch(path, parts.path) or ".." in parts.path):
                errors["url"] = "請核對 SEC EDGAR 原件路徑與申報編號"
        if not row.get("start"):
            errors["start"] = "請提供完整會計年度起日"
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", row.get("period", "")):
            errors["period"] = "請提供會計年度末日"
        if raw.get("end_year") and str(raw["end_year"]) != row.get("period", "")[:4]:
            errors["end_year"] = "缺口年份與期末日不同"
        if "start" not in errors and "period" not in errors:
            days = (date.fromisoformat(row["period"]) - date.fromisoformat(row["start"])).days
            if not 350 <= days <= 380:
                errors["start"] = "僅接受完整年度，不可混用季報或累計期中數"
    return row, errors


def classify(record, prior):
    """Use canonical observation periods and never roll a source version backwards."""
    row = record["row"]
    if any(row == old for _, old in prior):
        return "duplicate", "這份原件已匯入，保留目前版本"
    if not prior:
        return "add", ""
    # Snapshots precede batches in the general importer. Compare against the
    # last accepted extract while still checking every conflicting version.
    version, old = next(((v, r) for v, r in prior if r.get("disclosure")), prior[0])
    record["previous"] = dict(version=version, changes={
        k: [old.get(k), row.get(k)] for k in ("value", "unit", "version_id", "file_id", "published_at",
                                             "available_at", "obtained", "revised_at", "tag", "form")
        if row.get(k) != old.get(k)})
    if any(prev.get("disclosure") and prev.get("start") != row.get("start") for _, prev in prior):
        return "conflict", "同一期原件的觀測起日不一致，請先核對期間"
    if any(prev.get("unit") != row["unit"] for _, prev in prior):
        return "conflict", "單位不一致，請先核對原件"
    if not row.get("revised_at"):
        if all(not prev.get("reviewed") and not prev.get("historical_available_at")
               and prev.get("value") == row["value"] for _, prev in prior):
            return "add", "補充原件證據"
        return "conflict", "已有同期間資料，請核對原件或提供修訂時間與新版本"
    _, revision = availability.publication(row, row["market"])
    for _, prev in prior:
        if (prev.get("version_id") == row["version_id"] or
                row["market"] == "US" and prev.get("file_id") == row["file_id"]):
            return "conflict", "修訂需新的版本與對應申報編號"
        day, stamp = availability.publication(prev, row["market"])
        if not revision or day and (revision <= stamp if stamp else revision.date().isoformat() <= day):
            return "conflict", "修訂時間須晚於既有版本"
    return "add", "另存修訂版本"


def coverage(feed, data, entries):
    """Only count confirmed extracts. A missing filing is not evidence of zero revenue."""
    tw = feed == TW
    symbol = str(data.get("symbol", "")).strip().upper()
    if not re.fullmatch(r"[0-9]{4,6}" if tw else r"[A-Z][A-Z0-9.-]{0,19}", symbol) or ".." in symbol:
        raise ValueError("請輸入所選市場的股票代號")

    def index(value):
        if not isinstance(value, str) or not re.fullmatch(r"(19|20|21)[0-9]{2}" + (r"-(0[1-9]|1[0-2])" if tw else ""), value):
            raise ValueError("台股區間請填 YYYY-MM，美股請填會計年度結束年份 YYYY")
        return int(value[:4])*12 + int(value[-2:])-1 if tw else int(value)

    start, end = index(data.get("start")), index(data.get("end"))
    if not 0 <= end-start < (120 if tw else 30):
        raise ValueError("請核對起迄順序，最多 120 個月或 30 年")
    by_period = defaultdict(list)
    for version, row in entries:
        if row["symbol"] == symbol and row.get("disclosure", {}).get("feed") == feed:
            by_period[row["period"][:7 if tw else 4]].append(dict(row, batch=version))
    result = []
    for i in range(start, end+1):
        period = f"{i//12:04d}-{i%12+1:02d}" if tw else str(i)
        rows = by_period[period]
        result.append(dict(period=period, versions=rows,
                           reason="" if rows else "未匯入此期通過核對的原件",
                           nextStep="核對更正履歷" if rows else "下載缺口 CSV，核對" + TITLES[feed] + "後試匯"))
    return dict(symbol=symbol, periods=result)
