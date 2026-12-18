"""Issuer holdings adapters and concentration calculations."""

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from datetime import datetime
from html.parser import HTMLParser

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


def yuanta_holdings(client):
    url = "https://www.yuantaetfs.com/product/detail/0050/ratio"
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
    return rows, evidence("0050 持股比重", url, "元大投信", day, day, True, "基金持股")


def yuanta_flow(client):
    url = "https://www.yuantaetfs.com/tradeInfo/pcf/0050"
    parser = TextParts()
    parser.feed(client.get(url).decode("utf-8", errors="replace"))
    parts = parser.parts
    def following(label):
        for i, part in enumerate(parts):
            if part.rstrip("：: ").casefold() == label.casefold() and i+1 < len(parts):
                return parts[i+1]
        raise ValueError("官方申贖頁缺少欄位 " + label)
    shares = number(following("Total Outstanding Shares"))
    change = number(following("Net Change in Outstanding Shares"))
    nav = number(following("NAV Per Share").replace("NTD", ""))
    match = re.search(r"Trade Date\s*[:：]?\s*(20\d{2}/\d{2}/\d{2})", " ".join(parts), re.I)
    if not match or shares is None:
        raise ValueError("元大申贖資料格式無法辨識")
    day = match.group(1).replace("/", "-")
    return {"outstanding_units": shares, "net_unit_change": change, "nav": nav,
            "estimated_flow": change * nav if change is not None and nav is not None else None,
            "evidence": evidence("基金申贖資料", url, "元大投信", day, day, True, "基金資料")}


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
                         "sector": row.get(columns.get("Sector", "")) or None})
    metadata = " ".join(str(v) for row in table[:header] for v in row.values())
    match = re.search(r"(?:As of|as of)\s+([A-Za-z]+ \d{1,2} \d{4})", metadata)
    day = None
    if match:
        day = datetime.strptime(match.group(1), "%b %d %Y").date().isoformat()
    if not rows:
        raise ValueError("State Street 持股清單為空")
    return rows, evidence(symbol + " 基金持股", url, "State Street", day, day, True, "基金持股")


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
    if symbol == "0050" and asset["market"] == "TW":
        result = client.attempt("元大官方持股", lambda: yuanta_holdings(client))
        flow = client.attempt("元大基金申贖", lambda: yuanta_flow(client))
        if flow:
            data["fund"]["flow"] = flow
        if result:
            from .providers import TW_API
            companies = client.attempt("持股產業分類", lambda: client.json(
                TW_API + "opendata/t187ap05_L"), [])
            sectors = {r["公司代號"]: r.get("產業別") for r in companies}
            for row in result[0]:
                row["sector"] = sectors.get(row["symbol"])
    elif asset["market"] == "US" and (symbol == "SPY" or "SPDR" in asset["name"].upper()):
        result = client.attempt("State Street 官方持股", lambda: spdr_holdings(symbol, client))
    else:
        result = None
    if result:
        rows, source = result
        data["fund"].update(concentration(rows))
        data["fund"]["holdings_evidence"] = source
        data["sources"].append(source)
