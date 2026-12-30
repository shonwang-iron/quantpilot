"""Offline trial imports. Only confirmed, conflict-free observations enter the local library."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
import re
import sqlite3

from ..quant import catalog
from . import availability, disclosures, import_schema as schema, import_tables, market, refresh, thesis, transfer, transfer_catalog

LIMIT = 20 * 1024**2
SCHEMA = "quantpilot.import.v1"
LABELS = dict(add="可新增", duplicate="重複", conflict="衝突", rejected="拒收")


def database(root):
    path = catalog.path(root).parent / "standard_imports.sqlite3"
    if path.resolve()!=path:
        raise ValueError("匯入目錄無效")
    return path


def versions(root, kind, key=None):
    path = database(root)
    if not path.exists():
        return
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as con:
        sql = "SELECT version, payload, checksum FROM batches WHERE kind=? ORDER BY rowid DESC"
        for version, payload, checksum in con.execute(sql,(kind,)):
            rows = json.loads(payload)
            if catalog.digest(rows)!=checksum:
                raise ValueError("本機匯入版本校驗失敗")
            for row in rows:
                if key is None or asset(row)==key:
                    yield version, row


def asset(row):
    return row["market"]+"-"+row["symbol"]


def identity(kind, row):
    fields = schema.KEYS[kind].split()
    return (asset(row), *(row.get(k,"") for k in fields))


def comparable(kind,row):
    excluded = {"version_id","revised_at","published_at","available_at","action_check","factor","basis","reviewed"}
    if kind=="prices":
        excluded.add("product")
    return {k:row[k] for k in schema.SCHEMAS[kind].split() if k in row and k not in excluded}


def snapshot(root, key, kind):
    """Compare with a matching current report without creating one or requesting any data."""
    folder = root.resolve()/key
    if folder.resolve()!=folder or not folder.is_dir():
        return None, []
    stamp = thesis.latest_stamp(folder)
    if not stamp:
        return None, []
    doc = transfer.load(refresh.snapshot_path(root,key,stamp))
    data = doc["research"]["data"]
    obj = doc["asset"]
    if obj["market"]+"-"+obj["symbol"] != key:
        raise ValueError("本機研究快照代號不符")
    common = dict(market=obj["market"],symbol=obj["symbol"])
    rows = []
    if kind=="prices":
        for bar in data.get("prices",[]):
            row = dict(common,date=bar.get("date"),currency=obj["currency"],volume_unit="股")
            for k in ("open","high","low","close","adjusted","volume"):
                if bar.get(k) is not None:
                    row[k]=bar[k]
            rows.append(row)
    elif kind=="actions":
        for item in market.evidence(data).get("actions") or []:
            row = dict(common,date=item.get("date"),kind=item.get("kind"))
            if row["kind"]=="dividends":
                row.update(amount=item.get("value"),currency=obj["currency"])
                if item.get("payment_date"):
                    row["payment_date"]=item["payment_date"]
            else:
                row["ratio"]=item.get("value")
            rows.append(row)
    elif kind in ("facts","industry","news"):
        group = {"facts":data.get("facts"), "industry":(data.get("industry") or {}).get("series"),
                 "news":data.get("events")}[kind]
        for item in group or []:
            row=dict(item,**common)
            if kind=="industry":
                row.setdefault("industry",row.get("name"))
            rows.append(row)
    elif kind=="etf":
        fund=data.get("fund") or {}
        ref=fund.get("holdings_evidence") or {}
        for item in fund.get("holdings") or []:
            rows.append(dict(common,date=ref.get("event_date") or ref.get("published"),
                             component=item.get("symbol") or item.get("code"),weight=item.get("weight")))
    return obj.get("type"),rows


def supplemental(kind, row, old):
    """Only supply missing fields. Existing prices, payment dates and values are protected."""
    if not row.get("reviewed"):
        return False
    if kind=="prices":
        return (old.get("volume") in (None,0) and row.get("currency")==old.get("currency")
                and all(row.get(k)==old.get(k) for k in ("open","high","low","close"))
                and ("adjusted" not in row or row["adjusted"]==old.get("adjusted")))
    if kind=="actions":
        return (row.get("kind")=="dividends" and not old.get("payment_date")
                and row.get("amount")==old.get("amount") and row.get("currency")==old.get("currency"))
    if kind=="facts":
        return (row.get("unit")==old.get("unit") and row.get("value")==old.get("value")
                and (not old.get("start") or row.get("start")==old["start"])
                and not old.get("historical_available_at") and not old.get("reviewed"))
    return False


def classify(root, kind, records, feed=None):
    def observation(row):
        if not feed:
            return identity(kind, row)
        # The same month may appear as a month or its end date in older snapshots.
        period = availability.period_end(row.get("period"))
        return asset(row), period, row.get("metric")

    known, types = defaultdict(list), {}
    valid = [r for r in records if not r["errors"]]
    keys = {asset(r["row"]) for r in valid}
    if len(keys)>100:
        raise ValueError("單次最多 100 個標的，請拆檔")
    for key in keys:
        types[key], old = snapshot(root,key,kind)
        for row in old:
            known[observation(row)].append(("本機快照", row))
    for version,row in versions(root,kind):
        if asset(row) in keys:
            known[observation(row)].append((version,row))

    grouped = defaultdict(list)
    for record in valid:
        row = record["row"]
        product = types[asset(row)]
        if feed and product and product != "股票":
            record["errors"]["symbol"] = "申報資料只適用股票"
            continue
        if kind in ("etf","fees","nav") and product and product!="ETF":
            record["errors"]["symbol"]="本機標的不是 ETF"
            continue
        if kind=="prices" and product and product!=row["product"]:
            record["errors"]["product"]="與本機研究標的類型不同"
            continue
        grouped[observation(row)].append(record)
    key_field = schema.KEYS[kind].split()[0]
    for ident, group in grouped.items():
        prior = known.get(ident, [])
        first = group[0]
        # An identical value with contradictory evidence must not be resolved by file order.
        reviewed = any(r["row"].get("reviewed") for r in group)
        different = any((r["row"]!=first["row"] if reviewed else
                         comparable(kind,r["row"])!=comparable(kind,first["row"])) for r in group)
        for r in group:
            row = r["row"]
            value = comparable(kind,row)
            if different:
                state, why = "conflict","同檔重複鍵內容不同，請核對第 "+"、".join(str(x["line"]) for x in group[:8])+" 列"
            elif r is not first:
                state, why = "duplicate",f"與第 {first['line']} 列重複"
            elif feed:
                # Annual and quarterly facts can have the same end date.
                matches = [(v, old) for v, old in prior
                           if old.get("disclosure") or not old.get("start") or old["start"] == row.get("start")]
                state, why = disclosures.classify(r, matches)
            elif not prior:
                state, why = "add",""
            elif (kind in ("industry", "news") and row.get("reviewed")
                  and all(not old.get("reviewed") and comparable(kind,old)==value for _,old in prior)):
                state, why = "add","另存已核對的事件原件"
            elif (kind in schema.FUND_TYPES and row.get("reviewed")
                  and all(not old.get("reviewed") and row.get("value", row.get("weight")) ==
                          old.get("value", old.get("weight")) for _, old in prior)):
                state, why = "add","另存已核對的基金原件"
            elif all(supplemental(kind,row,old) for _,old in prior):
                changes = {"prices":("volume",),"actions":("payment_date",),
                           "facts":("published_at","available_at","version_id","start")}[kind]
                source,old = prior[0]
                r["previous"] = dict(version=source,changes={k:[old.get(k),row.get(k)] for k in changes
                                                             if old.get(k)!=row.get(k)})
                state,why = "add","補充原件證據，待健檢重驗"
            elif any(value==comparable(kind,old) for _,old in prior) and not (
                    kind in ("facts","industry") and row.get("reviewed") and row.get("revised_at")
                    and all(row["version_id"]!=old.get("version_id") for _,old in prior)):
                state, why = "duplicate","與既有資料重複"
            else:
                source, old = prior[0]
                changed = sorted(k for k in value.keys()|comparable(kind,old).keys() if value.get(k)!=old.get(k))
                r["previous"] = dict(version=source,changes={k:[old.get(k),row.get(k)] for k in changed})
                revised = row.get("revised_at")
                if (revised and row.get("version_id") and all(
                        row["version_id"]!=prev.get("version_id") and
                        (not prev.get("revised_at") or datetime.fromisoformat(revised)>datetime.fromisoformat(prev["revised_at"]))
                        for _,prev in prior)):
                    state, why = "add","另存修訂版本"
                else:
                    state, why = "conflict","與既有資料不同，請核對 "+"、".join(changed)
            r.update(state=state, reason=why, column=key_field)
    if kind=="etf":
        baskets=defaultdict(list)
        for r in valid:
            if r.get("state")=="add":
                row=r["row"]
                baskets[asset(row),row["date"]].append(r)
        existing = defaultdict(float)
        for (key,day,component), entries in known.items():
            weight = entries[0][1].get("weight")
            if isinstance(weight,(int,float)):
                existing[key,day]+=weight
        for ident,group in baskets.items():
            total=existing[ident]+sum(r["row"]["weight"] for r in group)
            flags={r["row"]["complete"] for r in group}
            if any(r["row"].get("reviewed") for r in group):
                total = sum(r["row"]["weight"] for r in group)
                sources = {tuple(r["row"].get(k) for k in ("reviewed","file_id","version_id","url",
                                                            "published_at","available_at","obtained")) for r in group}
                if len(sources)>1 or total>100.000001 or (True in flags and abs(total-100)>.000001):
                    for r in group:
                        r["errors"]["weight"]="核對持股需同批、同文件及時間，完整揭露須合計 100%"
            if len(flags)>1 or total>100.01 or True in flags and abs(total-100)>.01:
                for r in group:
                    r["errors"]["weight"]="同基準日揭露狀態須一致，權重合計不可超過 100%，完整揭露須合計 100%"


def trial(root, data, kind, *, profile=None):
    name, text = data.get("name"), data.get("content")
    headers, rows=import_tables.read(name,text,kind)
    feed = data.get("disclosure")
    if feed is not None and (profile or kind != "facts" or feed not in disclosures.TITLES):
        raise ValueError("請選擇支援的本機申報範本")
    fields = disclosures.fields(feed) if feed else schema.fields(kind)
    mapping=import_tables.mapping(kind,headers,data.get("mapping",{}),fields=fields)
    if data["op"]=="columns":
        return dict(headers=headers,mapping=mapping,examples=[row for _,row,_ in rows[:5]],total=len(rows))
    if feed and data.get("rightsConfirmed") is not True:
        raise ValueError("請確認有權在本機使用資料且已核對原件")
    if len([v for v in mapping.values() if v])!=len(set(mapping.values())-{""}):
        raise ValueError("多個來源欄位對應到同一欄，請調整對應或選擇忽略")
    defaults = data.get("defaults",{})
    if not isinstance(defaults,dict) or not defaults.keys()<=set(schema.COMMON.split()+["product","currency","volume_unit"]):
        raise ValueError("共通欄位無效")
    if any(not isinstance(v,str) or len(v)>2048 for v in defaults.values()):
        raise ValueError("共通欄位請使用 2,048 字元以內的文字")
    transfer_catalog.check_text(catalog.encode(defaults))
    now = datetime.now(timezone.utc)
    records=[]
    for line, raw, issue in rows:
        values = dict(defaults)
        values.update({mapping[k]:v for k,v in raw.items() if mapping.get(k) and v is not None and str(v).strip()})
        if issue:
            row,errors={},{"":issue}
        else:
            if feed:
                row,errors = disclosures.normalize(feed,values,now)
            else:
                row,errors=schema.normalize(kind,values,now)
            if profile:
                if row.get("market")!=profile["market"]:
                    errors["market"]="與來源設定市場不符"
                if profile["symbol"] and row.get("symbol")!=profile["symbol"]:
                    errors["symbol"]="與來源設定代號不符"
                if row.get("reviewed"):
                    errors["reviewed"]="自訂來源不可自行確認原件，請核對原件後以標準檔案匯入"
                # Never accept self-declared official status from a custom feed.
                trust="使用者提供" if profile["type"]=="local" else "第三方"
                row["source"]=trust+" · "+profile["name"]
        records.append(dict(line=line,row=row,errors=errors,raw=raw))
    classify(root,kind,records,feed)
    counts = Counter()
    accepted, issues, changes, preview = [], [], [], []
    names = {f["key"]:f["label"] for f in fields}
    inverse = {target:h for h,target in mapping.items() if target}
    for r in records:
        row, line = r["row"],r["line"]
        state = "rejected" if r["errors"] else r["state"]
        counts[state]+=1
        if state=="add":
            accepted.append(row)
        if r.get("previous"):
            changes.append(dict(line=line,**r["previous"]))
        if state!="add":
            failures=r["errors"] or {r["column"]:r["reason"]}
            for k,why in failures.items():
                value=r["raw"].get(inverse.get(k),row.get(k,""))
                issues.append(dict(line=line,field=names.get(k,"資料列"),column=inverse.get(k,k),
                                   value=str(value)[:150],reason=why,state=LABELS[state]))
        if len(preview)<8:
            preview.append(dict(line=line,state=LABELS[state],row=row))
    conditions = dict(format=SCHEMA,kind=kind,name=name,content=text,defaults=defaults,mapping=mapping)
    if feed:
        conditions.update(disclosure=feed, rightsConfirmed=True)
    if profile:
        conditions["sourceProfile"]={k:profile[k] for k in ("id","type","name","purpose","market","timezone") if k in profile}
    approval = catalog.digest([conditions,accepted,changes,issues])
    if data["op"]=="confirm":
        if data.get("confirm") is not True or data.get("approval")!=approval or not accepted:
            raise ValueError("試匯已過期、內容改變或無可新增列，請重新試匯並確認")
        return save(root,approval,conditions,accepted,changes)
    reference = sum(not (row.get("url") and row.get("available_at") and row.get("version_id")) for row in accepted)
    if kind in ("facts","industry","news") or kind in schema.FUND_TYPES:
        reference = sum(not row.get("reviewed") for row in accepted)
    return dict(reviewed=sum(bool(r.get("reviewed")) for r in accepted),approval=approval,counts={k:counts[k] for k in LABELS},total=len(records),
                reference=reference,preview=preview,issues=issues,changes=changes[:30],headers=headers,
                problemRows=[dict(line=r["line"],raw=r["raw"]) for r in records if r.get("state")!="add" or r["errors"]])


def save(root, version, original, rows, changes):
    db=database(root)
    db.parent.mkdir(parents=True,exist_ok=True)
    created=catalog.now()
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("""CREATE TABLE IF NOT EXISTS batches(
            version TEXT PRIMARY KEY, created TEXT, kind TEXT, name TEXT, total INTEGER,
            payload TEXT, checksum TEXT, original TEXT, changes TEXT)""")
        con.execute("INSERT INTO batches VALUES(?,?,?,?,?,?,?,?,?)",
                    (version,created,original["kind"],original["name"],len(rows),catalog.encode(rows),
                     catalog.digest(rows),catalog.encode(original),catalog.encode(changes)))
    return dict(version=version,created=created,total=len(rows))


def history(root, version=None):
    path=database(root)
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as con:
        if version is None:
            return [dict(version=v,created=t,kind=k,name=n,total=count) for v,t,k,n,count in con.execute(
                "SELECT version,created,kind,name,total FROM batches ORDER BY rowid DESC LIMIT 50")]
        record=con.execute("SELECT created,kind,payload,checksum,original,changes FROM batches WHERE version=?",
                           (version,)).fetchone()
        if not record:
            raise ValueError("找不到匯入版本")
        created,kind,payload,checksum,original,changes=record
        rows=json.loads(payload)
        if catalog.digest(rows)!=checksum:
            raise ValueError("版本校驗失敗")
        return dict(format=SCHEMA,kind=kind,version=version,created=created,rows=rows,
                    original=json.loads(original),changes=json.loads(changes))


def exchange(root, data):
    op,kind=data.get("op"),data.get("kind")
    if op=="schema":
        result = {k:dict(title=v,fields=schema.fields(k)) for k,v in schema.KINDS.items()}
        result["facts"]["disclosures"] = {k:dict(title=v,fields=disclosures.fields(k))
                                           for k,v in disclosures.TITLES.items()}
        return result
    try:
        if op == "coverage" and data.get("disclosure") in disclosures.TITLES:
            return disclosures.coverage(data["disclosure"], data, versions(root, "facts"))
        if op=="history":
            return history(root)
        if op=="read" and isinstance(data.get("version"),str) and re.fullmatch("[a-f0-9]{64}",data["version"]):
            return history(root,data["version"])
        if op in ("columns","preview","confirm") and isinstance(kind,str) and kind in schema.KINDS:
            return trial(root,data,kind)
    except (sqlite3.Error,KeyError,IndexError,TypeError,AttributeError,OverflowError,UnicodeError) as exc:
        raise ValueError("無法讀取本機資料或匯入格式錯誤，請核對檔案內容") from exc
    raise ValueError("請選擇資料類型及操作")
