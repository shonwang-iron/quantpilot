"""Dated industry evidence. No inference of a business relationship from co-mentions."""

import hashlib
import json
import math
import re
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .quality import day
from . import sessions

APPLE = ("https://www.apple.com/newsroom/2025/08/"
         "apple-increases-us-commitment-to-600-billion-usd-announces-ambitious-program/")
ROLES = ("上游", "下游", "競爭者", "相關企業")
INDICATORS = {"產業規模", "產業營收", "產能利用率", "市占率", "供給", "需求", "庫存", "資本支出", "總經", "評級", "市場預期",
              "地區權重", "年費率", "經理費率", "大戶持股", "外資持股", "融資餘額", "融券餘額"}
FIELDS = {
    "indicators": ("metric", "name", "unit", "period", "note"),
    "nodes": ("role", "name", "relation"),
    "series": ("period",),
    "outlook": ("text",),
    "peers": ("name", "metric", "unit", "period"),
    "impacts": ("name", "direction", "timing", "likelihood", "priced_in", "thesis_effect"),
}


def safe_url(url):
    if not isinstance(url, str) or len(url) > 2048 or re.search(r"[\s\\\x00-\x1f]", url):
        return False
    try:
        parts = urlsplit(url)
        return bool(parts.scheme == "https" and parts.hostname and parts.username is None
                    and parts.port != 0)
    except ValueError:
        return False


def load(path, key, cutoff):
    if path.resolve() != path or path.stat().st_size > 500000:
        raise ValueError("產業資料路徑或大小不符")
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    return validate(doc, key, cutoff)


def validate(doc, key, cutoff):
    if not isinstance(doc, dict) or doc.get("key") != key or set(doc) - {"key", "sector", *FIELDS}:
        raise ValueError("產業資料的代號或欄位不符")
    if not isinstance(doc.get("sector"), str) or not 0 < len(doc["sector"].strip()) <= 80:
        raise ValueError("請填入產業名稱")
    for group, fields in FIELDS.items():
        rows = doc.get(group, [])
        if not isinstance(rows, list) or len(rows) > 150:
            raise ValueError(group + " 須為至多 150 筆的陣列")
        seen = set()
        for r in rows:
            if not isinstance(r, dict) or any(
                    not isinstance(r.get(f), str) or not 0 < len(r[f].strip()) <= 500
                    for f in (*fields, "source", "date", "url")):
                raise ValueError(group + " 欄位缺漏")
            if not safe_url(r["url"]) or day(r["date"]) != r["date"] or r["date"] > cutoff:
                raise ValueError("需有 HTTPS 來源及不晚於研究日的發布日期")
            if group == "nodes" and (r["role"] not in ROLES or not isinstance(r.get("key", ""), str)
                    or r.get("key") and not re.fullmatch(r"(TW|US)-[A-Z0-9][A-Z0-9.-]{0,14}", r["key"])):
                raise ValueError("企業角色或代號不符")
            if group in ("series", "peers", "indicators") and (type(r.get("value")) not in (int, float)
                                                  or not math.isfinite(r["value"])):
                raise ValueError("產業及同業觀測值須為有限數字")
            if group == "series" and (day(r["period"]) != r["period"] or r["period"] > r["date"]
                                      or r["period"] in seen or r["value"] < -100):
                raise ValueError("季末日期錯誤、重複或產業營收年增率低於 -100%")
            if group == "series" and quarter(r) is None:
                raise ValueError("需採標準季末或明列財季及佐證網址，營收年增率單位為 %")
            if group == "outlook" and (type(r.get("years")) is not int or r["years"] not in (1, 3, 5)
                                       or r["years"] in seen):
                raise ValueError("展望期間須為不重複的 1、3、5 年")
            if group == "impacts" and (type(r.get("impact")) is not int or not 1 <= r["impact"] <= 5
                                       or r["direction"] not in ("正面", "中性", "負面")):
                raise ValueError("請提供影響方向及 1～5 級影響程度")
            if group in ("series", "outlook"):
                seen.add(r["period"] if group == "series" else r["years"])
            if group == "indicators":
                token = (r["metric"], r["name"], r["period"])
                if (r["metric"] not in INDICATORS or token in seen or day(r["period"]) != r["period"]
                        or r["period"] > r["date"] or abs(r["value"]) > 1e18):
                    raise ValueError("請確認指標類別、觀測日期、數值及重複資料")
                if r["metric"] in {"產能利用率", "市占率", "地區權重", "年費率", "經理費率", "大戶持股", "外資持股"} and (
                        r["unit"] != "%" or not 0 <= r["value"] <= 100):
                    raise ValueError("比例須以 % 表示並介於 0～100")
                if r["metric"] in {"融資餘額", "融券餘額"} and (r["unit"] != "張" or r["value"] < 0):
                    raise ValueError("餘額請使用非負張數")
                seen.add(token)
            extra = {"nodes": ("key",), "series": ("value", "fiscal_period", "fiscal_url", "unit", "basis"), "peers": ("value",), "indicators": ("value",),
                     "impacts": ("impact",), "outlook": ("years",)}[group]
            if set(r) - {*fields, *extra, "source", "date", "url"}:
                raise ValueError(group + " 有未知欄位")
    return doc


def edit(folder, request):
    """Only persist validated local inputs. Never mutate a research snapshot."""
    path = folder / "industry.json"
    if path.resolve() != path or not folder.is_dir() or (path.exists() and path.stat().st_size > 500000):
        raise ValueError("產業資料路徑或大小不符")
    original = path.read_bytes() if path.exists() else b""
    version = hashlib.sha256(original).hexdigest()
    if "content" not in request:
        empty = dict(key=folder.name, sector="", **{k: [] for k in FIELDS})
        return {"content": original.decode("utf-8-sig") if original else json.dumps(empty, indent=2),
                "version": version}
    if request.get("version") != version:
        raise ValueError("資料已變動，請保留草稿並重新讀取")
    if not isinstance(request["content"], str):
        raise ValueError("請貼入 JSON 文字")
    doc = validate(json.loads(request["content"]), folder.name, date.today().isoformat())
    body = json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False).encode()
    if len(body) > 500000:
        raise ValueError("產業資料過大")
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
        pending = Path(tmp.name)
        tmp.write(body)
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)
    return {"version": hashlib.sha256(body).hexdigest()}


def quarter(row):
    """Calendar quarter, or an explicitly documented issuer fiscal quarter."""
    end = day(row.get("period"))
    if not end or row.get("unit", "%") != "%" or row.get("basis", "revenue_yoy") != "revenue_yoy":
        return None
    fiscal = row.get("fiscal_period")
    if fiscal or row.get("fiscal_url"):
        if not (isinstance(fiscal, str) and re.fullmatch(r"\d{4}-Q[1-4]", fiscal)
                and safe_url(row.get("fiscal_url")) and abs(int(fiscal[:4])-int(end[:4])) <= 1):
            return None
        return int(fiscal[:4])*4 + int(fiscal[-1])
    ends = ("03-31", "06-30", "09-30", "12-31")
    if end[5:] in ends:
        return int(end[:4])*4 + ends.index(end[5:])+1
    return None


def available_series(rows, cutoff, market):
    valid = []
    for row in rows:
        stamp = day(row.get("date"))
        if not stamp or quarter(row) is None or row["period"] > stamp or not safe_url(row.get("url")):
            continue
        effective = sessions.event_time(dict(published=stamp, published_at=row.get("published_at")),
                                        market).get("effective_session")
        if effective and effective <= cutoff:
            valid.append(dict(row, effective=effective))
    return sorted(valid, key=lambda r: r["period"])


def recent_quarters(series, cutoff):
    rows = series[-3:]
    ids = [quarter(r) for r in rows]
    if len(rows) != 3 or None in ids or len({bool(r.get("fiscal_period")) for r in rows}) != 1:
        return False
    if not all(day(r.get("date")) and r["period"] <= r["date"] and
               (r["date"] < cutoff or r["date"] == cutoff and r.get("published_at") and r.get("session")==cutoff)
               and safe_url(r.get("url"))
               for r in rows):
        return False
    periods = [date.fromisoformat(r["period"]) for r in rows]
    return (0 <= (date.fromisoformat(cutoff)-periods[-1]).days <= 150
            and all(b == a+1 for a, b in zip(ids, ids[1:]))
            and all(80 <= (b-a).days <= 100 for a, b in zip(periods, periods[1:])))


def cycle(series, cutoff):
    """Descriptive proxy only. Require three consecutive, recent industry quarters."""
    if len(series)>=3 and len({str(r.get("name") or "").strip() for r in series[-3:]}) > 1:
        return "未評估", "最近三季產業名稱不一致，不能拼接。"
    if not recent_quarters(series, cutoff):
        return "未評估", "需連續三季產業營收年增率，最近季末距研究日須在 150 天內。"
    a, b, c = [r["value"] for r in series[-3:]]
    if b <= 0 and c > b:
        stage = "復甦"
    elif c < 0:
        stage = "衰退"
    elif c > b:
        stage = "成長"
    elif b > a and b > 0 and c >= 0:
        stage = "高峰跡象"
    else:
        stage = "放緩" if c < b else "未評估"
    return stage, f"近三季產業營收年增率 {a:g}% → {b:g}% → {c:g}%。單指標推論，仍需核對需求、庫存與訂單。"


def analyse(asset, data, ai, cutoff):
    key = asset["market"] + "-" + asset["symbol"]
    local = data.get("industry") or {}
    sector = local.get("sector") or asset.get("sector")
    nodes, peers, impacts = [], [], []
    if key in ("TW-2330", "US-AAPL") and cutoff >= "2025-08-06":
        sector = sector or ("晶圓代工" if key == "TW-2330" else "消費電子")
        links = ([("上游", "GlobalWafers America", "", "公告規劃供應 300 mm 晶圓，實際交付待核實。"),
                  ("下游", "Apple", "US-AAPL", "公告時亞利桑那廠已為 Apple 生產晶片。")]
                 if key == "TW-2330" else
                 [("上游", "台積電", "TW-2330", "公告時亞利桑那廠已為 Apple 生產晶片。")])
        for role, name, code, detail in links:
            nodes.append(dict(role=role, name=name, key=code, relation=detail, urls=[APPLE],
                              date="2025-08-06", source="Apple Newsroom", status="官方歷史公告"))
    for rows, group in ((nodes, "nodes"), (impacts, "impacts"), (peers, "peers")):
        for r in local.get(group, []):
            if (r.get("date") or "") > cutoff:
                continue
            rows.append(dict(r, urls=[r["url"]], status="本機補充，待核實"))
    evidence = {e["url"]: e for e in (ai or {}).get("events", []) if e.get("url")}
    for group, rows in (("chain", nodes), ("trends", impacts), ("competitors", peers)):
        for r in (ai or {}).get(group, []):
            urls = [u for u in r.get("urls", []) if safe_url(u)]
            if urls and (group != "chain" or r["role"] in ROLES):
                ref = evidence.get(urls[0], {})
                published = day((ref.get("published") or "")[:10])
                if not published or published <= cutoff:
                    rows.append(dict(r, urls=urls, source=ref.get("source") or "AI 引用",
                                     date=published, status="AI 推論，待核實"))
    outlook = [dict(r, status="本機補充，待核實") for r in local.get("outlook", [])]
    for r in (ai or {}).get("industry_outlook", []):
        urls = [u for u in r["urls"] if safe_url(u)]
        published = day(r.get("published"))
        if urls and (not published or published <= cutoff):
            outlook.append(dict(r, urls=urls, url=urls[0], source="AI 引用", date=published,
                                status="AI 推論，待核實"))
    series = available_series(local.get("series", []), cutoff, asset["market"])
    stage, reason = cycle(series, cutoff)
    return dict(sector=sector or "產業未分類", cycle=stage, reason=reason, nodes=nodes,
                peers=peers, impacts=impacts, series=series, outlook=outlook,
                indicators=[r for r in [*local.get("indicators", []), *data.get("public_series", [])]
                            if r["date"] <= cutoff])


def flow_history(history, latest, cutoff):
    days = {}
    for item in [*history, {"flow": latest}]:
        flow = item.get("flow") or {}
        if day(flow.get("date")) and flow["date"] <= cutoff and flow.get("net_shares"):
            days[flow["date"]] = flow
    return [days[d] for d in sorted(days)[-90:]]
