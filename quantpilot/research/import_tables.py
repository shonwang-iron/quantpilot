"""UTF-8 table readers. Preserve text identifiers and physical source line numbers."""
import csv
import io
import json

from ..quant import catalog
from . import import_schema as schema, transfer_catalog

LIMIT = 5000


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON 欄名重複")
    return obj


def adapt(doc, kind):
    """Also accept rows nested in exchange, repair and signal documents."""
    if isinstance(doc,list):
        return doc
    if not isinstance(doc,dict):
        raise ValueError("請選擇 JSON 物件或陣列")
    data = doc.get("data",doc)
    rows = data if isinstance(data,list) else None
    if isinstance(data,dict):
        rows = data.get("rows") if kind=="industry" and isinstance(data.get("industry"),str) else data.get(kind, data.get("rows"))
        if kind=="industry" and rows is None:
            rows = data.get("series")
    if rows is None:
        if "format" in doc or "data" in doc:
            raise ValueError("檔案缺少所選類型的資料")
        return [doc]
    if not isinstance(rows,list):
        raise ValueError("JSON 資料欄位須為陣列")
    base = {k:doc[k] for k in schema.COMMON.split()+["currency","product"] if k in doc}
    if isinstance(doc.get("key"),str) and "-" in doc["key"]:
        base["market"], base["symbol"] = doc["key"].split("-",1)
    if kind=="prices" and isinstance(doc.get("priceEvidence"),dict):
        ref = doc["priceEvidence"]
        base.update({k:ref[k] for k in ("source","url","obtained") if k in ref})
        if ref.get("actions")==[]:
            base["action_check"]="無事件"
    output = []
    for row in rows:
        if not isinstance(row,dict):
            output.append(row)
            continue
        values = dict(base, **row)
        if kind=="actions" and "value" in row:
            name = "ratio" if row.get("kind")=="splits" else "amount"
            values.setdefault(name,row["value"])
        if kind=="prices" and doc.get("format") in ("quantpilot.exchange.v1","quantpilot.repair.v1"):
            values.setdefault("basis","原始")
            values.setdefault("volume_unit","股")
            if values.get("unadjusted"):
                values.pop("adjusted",None)
        if kind=="etf" and isinstance(row.get("holdings"),list):
            for holding in row["holdings"]:
                if not isinstance(holding,dict):
                    output.append(holding)
                    continue
                output.append(dict({k:v for k,v in values.items() if k!="holdings"}, component=holding.get("symbol") or holding.get("code"),
                                   weight=holding.get("weight")))
        else:
            output.append(values)
    return output


def read(name, text, kind):
    if not isinstance(name,str) or not 0<len(name)<=180 or "/" in name or "\\" in name:
        raise ValueError("請使用本機檔案名稱")
    if not isinstance(text,str) or not text or len(text.encode())>8*1024**2 or "\0" in text:
        raise ValueError("請選擇 8 MiB 以內的 UTF-8 檔案")
    transfer_catalog.check_text(name)
    transfer_catalog.check_text(text)
    text = text.lstrip("\ufeff")
    ext = name.lower().rsplit(".",1)[-1]
    rows, headers = [], []
    expanded = 0

    def append(line, obj, error=""):
        if len(rows)>=LIMIT:
            raise ValueError("單次上限 5,000 列，請拆檔")
        if not isinstance(obj,dict):
            error = error or "每筆資料必須是物件"
            obj = {}
        nonlocal expanded
        serialized = catalog.encode(obj)
        expanded += len(serialized.encode())
        if expanded > 24*1024**2:
            raise ValueError("展開資料後超過 24 MiB，請拆檔")
        transfer_catalog.check_text(serialized)
        cells = {k:v for k,v in obj.items() if not isinstance(v,(list,dict))}
        evidence = obj.get("evidence")
        if isinstance(evidence,dict):
            for key in ("url","source","obtained","published_at","available_at","revised_at","version_id","file_id"):
                if evidence.get(key) is None:
                    continue
                if isinstance(evidence[key],(list,dict)) or (key in cells and cells[key]!=evidence[key]):
                    error = "原件證據與資料欄位矛盾或格式不符，請核對 "+key
                else:
                    cells[key] = evidence[key]
        for key in cells:
            if not key.strip() or len(key)>120 or (len(headers)>=100 and key not in headers):
                raise ValueError("欄名不可留空或過長，每檔最多 100 欄")
            if key not in headers:
                headers.append(key)
        rows.append((line,cells,error))

    if ext=="csv":
        reader = csv.reader(io.StringIO(text,newline=""),strict=True)
        try:
            headers = [v.strip() for v in next(reader,[])]
            if not headers or not all(headers) or len(set(headers))!=len(headers) or len(headers)>100:
                raise ValueError("CSV 欄名不可空白或重複，最多 100 欄")
            line = reader.line_num+1
            for values in reader:
                if values:
                    append(line,dict(zip(headers,values)),"欄數與表頭不符" if len(values)!=len(headers) else "")
                line=reader.line_num+1
        except csv.Error as exc:
            raise ValueError(f"第 {reader.line_num} 列 CSV 引號或欄位長度有誤") from exc
    elif ext=="jsonl":
        for i,raw in enumerate(text.splitlines(),1):
            if not raw.strip():
                continue
            try:
                item = json.loads(raw,object_pairs_hook=unique)
            except ValueError:
                append(i,{"原始內容":raw},"JSON 格式錯誤或欄名重複")
                continue
            append(i,item)
    elif ext=="json":
        try:
            doc = json.loads(text,object_pairs_hook=unique)
        except json.JSONDecodeError as exc:
            raise ValueError(f"第 {exc.lineno} 列、第 {exc.colno} 字元 JSON 格式錯誤") from exc
        for i,obj in enumerate(adapt(doc,kind),1):
            append(i,obj)
    else:
        raise ValueError("請選擇 CSV、JSON 或 JSONL")
    if not rows:
        raise ValueError("沒有可試匯的資料列")
    return headers,rows


def mapping(kind, headers, custom, *, fields=None):
    fields = fields or schema.fields(kind)
    aliases = {a.strip().casefold():f["key"] for f in fields for a in f["aliases"] if a}
    if not isinstance(custom,dict) or not custom.keys() <= set(headers):
        raise ValueError("欄位對應已改變，請重新讀取")
    result = {}
    for h in headers:
        target = custom.get(h,aliases.get(h.strip().casefold(),""))
        if not isinstance(target,str) or target and target not in aliases.values():
            raise ValueError("目標欄位無效")
        result[h]=target
    return result
