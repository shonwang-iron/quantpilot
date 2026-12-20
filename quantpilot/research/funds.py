"""Issuer holdings adapters and concentration calculations."""

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from datetime import datetime
from html import unescape
from html.parser import HTMLParser

from . import issuers
from .providers import evidence, number


class TextParts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def yuanta_holdings(client, symbol="0050"):
    url = f"https://www.yuantaetfs.com/product/detail/{symbol}/ratio"
    parser = TextParts()
    parser.feed(client.get(url).decode("utf-8", errors="replace"))
    parts = parser.parts
    rows = []
    for i, item in enumerate(parts):
        if item != "商品代碼":
            continue
        # Issuer pages repeat the four field labels for each holding.
        block = parts[i + 1:i + 18]
        fields = {}
        for label in ("商品名稱", "商品數量", "商品權重"):
            if label in block:
                j = block.index(label)
                fields[label] = block[j + 1] if j + 1 < len(block) else ""
        if len(fields) != 3 or not block:
            continue
        code = block[0]
        weight = number(fields["商品權重"])
        if re.fullmatch(r"[A-Z0-9]{4,8}", code) and weight is not None and 0 < weight <= 100:
            rows.append({"symbol": code, "name": fields["商品名稱"], "weight": weight,
                         "sector": None})
    match = re.search(r"(?:交易日期|Trade Date)\s*[:：]?\s*(20\d{2}[/\-]\d{2}[/\-]\d{2})",
                      " ".join(parts), re.I)
    if not rows or not match:
        raise ValueError("元大持股頁格式或交易日期無法辨識")
    day = match.group(1).replace("/", "-")
    return rows, evidence(symbol + " 持股比重", url, "元大投信", day, day, True, "基金持股")


def yuanta_flow(client, symbol="0050"):
    url = f"https://www.yuantaetfs.com/tradeInfo/pcf/{symbol}"
    parser = TextParts()
    parser.feed(client.get(url).decode("utf-8", errors="replace"))
    parts = parser.parts
    def following(*labels):
        for i, part in enumerate(parts):
            if part.rstrip("：: ").casefold() in [x.casefold() for x in labels] and i+1 < len(parts):
                return parts[i+1]
        raise ValueError("官方申贖頁缺少欄位 " + labels[0])
    shares = number(following("Total Outstanding Shares", "已發行受益權單位總數", "已發行單位總數"))
    change = number(following("Net Change in Outstanding Shares", "與前日已發行單位差異數",
                              "受益權單位數增減", "已發行單位數增減"))
    nav = number(re.sub(r"NTD|NT\$|新台幣|元|\$", "", following("NAV Per Share", "每單位淨值",
                      "每受益權單位淨資產價值", "每受益權單位淨資產價值(元)")))
    text = " ".join(parts)
    match = re.search(r"(20\d{2}/\d{2}/\d{2})\s*(?:NAV Per Share|每受益權單位淨資產價值)", text, re.I)
    if not match:
        match = re.search(r"(?:Trade Date|交易日期)\s*[:：]?\s*(20\d{2}/\d{2}/\d{2})", text, re.I)
    if not match or shares is None:
        raise ValueError("元大申贖資料格式無法辨識")
    day = match.group(1).replace("/", "-")
    return {"outstanding_units": shares, "net_unit_change": change, "nav": nav,
            "estimated_flow": change * nav if change is not None and nav is not None else None,
            "evidence": evidence("基金申贖資料", url, "元大投信", day, day, True, "基金資料")}


def yuanta_profile(client, symbol):
    url = f"https://www.yuantaetfs.com/product/detail/{symbol}/Basic_information"
    parser = TextParts()
    parser.feed(client.get(url).decode("utf-8", errors="replace"))
    text = " ".join(parser.parts)
    def extract(pattern):
        m = re.search(pattern, text, re.I)
        return m[1].strip()[:320] if m else None
    management = extract(r"(?:Management Fee|經理費)\s*(.*?)\s*(?:Custodian Fee|保管費)")
    custody = extract(r"(?:Custodian Fee|保管費)\s*(.*?)\s*(?:Index Profile|指數介紹)")
    rules = extract(r"(?:Adjustment Rule|成分股審核與調整)\s*(.*?)\s*(?:是否Smart|Smart Beta|客製化指數|是否為)")
    roe = number(extract(r"(?:\bROE|股東權益報酬率\s*[（(]%[）)])\s*(-?[\d.]+)"))
    period = extract(r"(?:ETF Characteristic|基金特性|基金特色|投資組合特性|基金指標|基金特性指標)\s*(20\d\d/\d\d/\d\d)")
    if not period:
        period = extract(r"(20\d\d/\d\d/\d\d)\s*(?:ETF數值係以|本益比|P/E Ratio)")
    if not management and not rules and roe is None:
        raise ValueError("元大費率與指數資料無法辨識")
    return dict(management=management, custody=custody, rules=rules, roe=roe,
                evidence=evidence("費率、指數及持股特性", url, "元大投信",
                                  period.replace("/", "-") if period else None, official=True, kind="基金概況"))


def xlsx_rows(payload):
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(payload)) as book:
        if sum(item.file_size for item in book.infolist()) > 80 * 1024 * 1024:
            raise ValueError("試算表解壓縮大小超過限制")
        strings = []
        if "xl/sharedStrings.xml" in book.namelist():
            root = ET.fromstring(book.read("xl/sharedStrings.xml"))
            strings = ["".join(t.text or "" for t in item.findall(".//m:t", ns))
                       for item in root.findall("m:si", ns)]
        root = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
        result = []
        for row in root.findall(".//m:row", ns):
            values = {}
            for cell in row.findall("m:c", ns):
                ref = re.match(r"[A-Z]+", cell.get("r", ""))
                if not ref:
                    continue
                value = cell.findtext("m:v", "", ns)
                if cell.get("t") == "s" and value:
                    value = strings[int(value)]
                elif cell.get("t") == "inlineStr":
                    value = "".join(t.text or "" for t in cell.findall(".//m:t", ns))
                values[ref.group()] = value
            result.append(values)
        return result


def spdr_holdings(symbol, client):
    url = ("https://www.ssga.com/library-content/products/fund-data/etfs/us/"
           "holdings-daily-us-en-" + symbol.lower() + ".xlsx")
    table = xlsx_rows(client.get(url))
    header = next((i for i, row in enumerate(table)
                   if {"Name", "Ticker", "Weight"}.issubset(set(row.values()))), None)
    if header is None:
        raise ValueError("State Street 持股欄位格式無法辨識")
    columns = {v: k for k, v in table[header].items()}
    rows = []
    for row in table[header + 1:]:
        weight = number(row.get(columns["Weight"]))
        name = row.get(columns["Name"], "")
        if name and weight is not None and 0 < weight <= 100:
            rows.append({"symbol": row.get(columns["Ticker"]), "name": name, "weight": weight,
                         "region": row.get(columns.get("Country", "")) or row.get(columns.get("Location", "")),
                         "sector": row.get(columns.get("Sector", "")) or None})
    metadata = " ".join(str(v) for row in table[:header] for v in row.values())
    match = re.search(r"(?:As of|as of)\s+([A-Za-z]+ \d{1,2} \d{4})", metadata)
    day = None
    if match:
        day = datetime.strptime(match.group(1), "%b %d %Y").date().isoformat()
    if not rows:
        raise ValueError("State Street 持股清單為空")
    return rows, evidence(symbol + " 基金持股", url, "State Street", day, day, True, "基金持股")


IVV_URL = "https://www.ishares.com/us/products/239726/ishares-core-s-p-500-etf"


def ivv_holdings(client):
    url = IVV_URL + "/latest-holdings.csv"
    table = list(csv.reader(io.StringIO(client.get(url).decode("utf-8-sig"))))
    if not table or table[0] != ["iShares Core S&P 500 ETF"]:
        raise ValueError("iShares 基金身分不符")
    stamp = next((r[1] for r in table if len(r) > 1 and r[0] == "Fund Holdings as of"), "")
    stamp = datetime.strptime(stamp, "%b %d, %Y").date().isoformat()
    header = next((i for i, r in enumerate(table) if {"Ticker", "Market Weight", "Asset Class"} <= set(r)), None)
    if header is None:
        raise ValueError("IVV 缺少市值權重欄位")
    rows = []
    for values in table[header+1:]:
        row = dict(zip(table[header], values))
        weight = number(row.get("Market Weight"))
        if (row.get("Asset Class") == "Equity" and row.get("Ticker") and weight and 0 < weight <= 100):
            rows.append(dict(symbol=row["Ticker"], name=row["Name"], sector=row.get("Sector"),
                             region=row.get("Location"), weight=weight))
    if stamp > datetime.now().date().isoformat() or not rows or sum(r["weight"] for r in rows) > 101:
        raise ValueError("IVV 股票權重異常")
    return rows, evidence("IVV 已揭露股票市值權重", url, "iShares", stamp, stamp, True, "基金持股")


def ivv_profile(client):
    url = "https://www.ishares.com/us/products/239726/ishares-core-sp-500-etf"
    page = unescape(client.get(url).decode("utf-8"))
    if '"ticker":"IVV"' not in page:
        raise ValueError("iShares 商品代號不符")
    def field(name):
        match = re.search(r'"name":"' + name + r'","value":("[^"]+")', page)
        return json.loads(match[1]) if match else None
    index = field("Benchmark Index")
    fee = number(field("Expense Ratio:"))
    if not index or fee is None or not 0 <= fee <= 100:
        raise ValueError("IVV 指數或總費用率欄位缺漏")
    # This page gives no fee effective date. Keep the observed date distinct.
    return dict(index=index, expense_pct=fee, evidence=evidence(
        "IVV 指數與公開說明書費率", url, "iShares", official=True, kind="基金概況"))


def concentration(rows):
    ordered = sorted(rows, key=lambda r: r["weight"], reverse=True)
    sectors = defaultdict(float)
    for row in ordered:
        if row.get("sector"):
            sectors[row["sector"]] += row["weight"]
    return {"count": len(ordered), "disclosed_weight": sum(r["weight"] for r in ordered),
            "top5_weight": sum(r["weight"] for r in ordered[:5]),
            "sectors": dict(sectors), "holdings": ordered}


def collect_fund(asset, client, data):
    symbol = asset["symbol"]
    identity = issuers.identify(asset)
    if not identity:
        client.errors.append("發行商持股：代號與發行商未核對，未套用其他基金資料")
        return
    fund = data.setdefault("fund", {})
    fund["issuer"] = identity["issuer"]
    if asset["market"] == "US" and symbol in issuers.BENCHMARKS:
        index, url = issuers.BENCHMARKS[symbol]
        fund["index"] = index
        data["sources"].append(evidence("追蹤指數名稱（本機對照，須核對最新公開說明書）", url,
                                        identity["issuer"], kind="指數對照"))
    if identity["adapter"] == "yuanta":
        result = client.attempt("元大官方持股", lambda: yuanta_holdings(client, symbol))
        profile = client.attempt("元大基金概況", lambda: yuanta_profile(client, symbol))
        if profile:
            data["fund"]["profile"] = profile
            data["sources"].append(profile["evidence"])
        flow = client.attempt("元大基金申贖", lambda: yuanta_flow(client, symbol))
        if flow:
            data["fund"]["flow"] = flow
        if result:
            from .providers import TW_API
            companies = client.attempt("持股產業分類", lambda: client.json(
                TW_API + "opendata/t187ap05_L"), [])
            sectors = {r["公司代號"]: r.get("產業別") for r in companies}
            for row in result[0]:
                row["sector"] = sectors.get(row["symbol"])
    elif identity["adapter"] == "ishares":
        result = client.attempt("iShares 官方持股", lambda: ivv_holdings(client))
        profile = client.attempt("iShares 基金概況", lambda: ivv_profile(client))
        if profile:
            fund.update(profile=profile, index=profile["index"])
            data["sources"].append(profile["evidence"])
    elif identity["adapter"] == "spdr":
        result = client.attempt("State Street 官方持股", lambda: spdr_holdings(symbol, client))
    else:
        result = None
    if result:
        rows, source = result
        data["fund"].update(concentration(rows))
        data["fund"]["holdings_evidence"] = source
        data["sources"].append(source)
