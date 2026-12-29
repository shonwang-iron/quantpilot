"""Append-only forecast records. Corrections leave the original data intact."""
import json
import sqlite3
import uuid
import zlib
from contextlib import closing
from datetime import datetime

from .. import catalog
from ..models import metrics


def checked(body, checksum):
    data = json.loads(body)
    if catalog.digest(data) != checksum:
        raise ValueError("預測或結算紀錄校驗失敗")
    return data


def insert(con, table, fields, payload):
    values = (*fields, catalog.encode(payload), catalog.digest(payload))
    con.execute(f"INSERT INTO {table} VALUES ({','.join('?' for _ in values)})", values)


def specification(view, model):
    """Stable across issue dates, separate across model, program, feature and baseline changes."""
    base = next((m for m in view["models"] if m["model"] == "median"), {})
    return dict(model=model["model"], version=model["version"], baseline=base.get("version"),
                recipe=view.get("recipe"), program=view.get("program"), python=view.get("python"),
                calendar=view["calendar"], unit=view["unit"], length=view["length"], basis=view["basis"],
                features=view.get("features"), packages={r["model"]:r.get("package")
                    for r in view.get("optional", []) if r.get("package")})


def register(con, run, version, view, created, calendar_digest=None):
    # Date, calendar, basis, horizon and algorithm define one forward observation.
    # Revisions to the same snapshot must never create another scored prediction.
    count = 0
    reference = next((m["version"] for m in view["models"] if m["model"]=="median"), None)
    for m in view["models"]:
        if m["center"] is None:
            continue
        identity = {k:view[k] for k in ("key","origin","calendar","unit","length","basis")}
        identity.update(model=m["model"], version=m["version"])
        ident = catalog.digest(identity)
        if con.execute("SELECT 1 FROM forecasts WHERE id=?", (ident,)).fetchone():
            continue
        row = {k:view[k] for k in ("key","currency","source","url","stamp","origin","price","days",
                                   "unit","length","basis","calendar","target","due","train","bands")}
        row.update({k:m[k] for k in ("method","model","version","center","prediction","direction",
                                      "assumption","calibration","status")})
        row.update(train=m.get("train",view["train"]),trainEnd=m.get("trainEnd",view["origin"]),
                   impact=m.get("impact",{}),regime=view.get("regime","未知"),
                   assetType=view.get("assetType","未知"),recipe=view.get("recipe"))
        spec = specification(view, m)
        row.update(modelRelease=catalog.digest(spec), specification=spec)
        row.update(id=ident, referenceVersion=reference, created=created, dataVersion=version, run=run, calendarDigest=calendar_digest,
                   invalidation="資料修訂、拆股、口徑變更或日曆異動時需重新核對",
                   low=row["bands"][0]["low"] if row["bands"] else None,
                   high=row["bands"][-1]["high"] if row["bands"] else None)
        if m.get("model") not in ("zero","mean","median"):
            # Empirical scenario bands belong to the benchmarks, not fitted models.
            row.update(low=None,high=None)
        insert(con, "forecasts", (ident,view["key"],run,version), row)
        count += 1
    return count


def archive(con, run, version, view, created):
    checksum = catalog.archive(con,catalog.encode(view).encode())
    term = str(view["length"])+(" 月" if view["unit"]=="months" else " 交易日")
    con.execute("INSERT INTO forecast_studies VALUES (?,?,?,?,?,?)",
                (run,view["key"],version,checksum,created,term))
    con.execute("UPDATE runs SET result=? WHERE id=?",(checksum,run))


def studies(root, key, run=None):
    db = catalog.path(root)
    if db.is_file():
        with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as con:
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='forecast_studies'").fetchone():
                if run is None:
                    return [dict(run=r,term=t,created=d,stamp=s) for r,t,d,s in con.execute(
                        "SELECT a.run_id,a.term,a.created,f.stamp FROM forecast_studies a "
                        "JOIN frozen_inputs f ON f.version=a.version AND f.asset=a.asset "
                        "WHERE a.asset=? ORDER BY a.rowid DESC",(key,))]
                row = con.execute("SELECT result,content_zlib,version FROM forecast_studies "
                                  "JOIN objects ON objects.id=result WHERE asset=? AND run_id=?",(key,run)).fetchone()
                if row:
                    try:
                        view = checked(zlib.decompress(row[1]),row[0])
                    except zlib.error as exc:
                        raise ValueError("比較試算內容損毀") from exc
                    if view["key"]!=key or view["dataVersion"]!=row[2]:
                        raise ValueError("比較試算版本不符")
                    return dict(view,archived=run)
    if run is not None:
        raise ValueError("找不到比較試算")
    return []


def records(con, key, now):
    entries = {}
    for fid,body,checksum in con.execute("SELECT id,payload,checksum FROM forecasts WHERE asset=? ORDER BY rowid DESC", (key,)):
        original = checked(body,checksum)
        if original["id"] != fid or original["key"] != key:
            raise ValueError("預測識別碼不符")
        if "modelRelease" in original and catalog.digest(original.get("specification")) != original["modelRelease"]:
            raise ValueError("正式預測模型版本校驗失敗")
        state = "待到期" if now < datetime.fromisoformat(original["due"]) else "到期待結算"
        entries[fid] = dict(original=original, state=state, history=[], reviews=[])
    for table, dest in [("settlements","history"), ("forecast_reviews","reviews")]:
        for fid,body,checksum in con.execute(
                f"SELECT t.forecast_id,t.payload,t.checksum FROM {table} t "
                "JOIN forecasts f ON f.id=t.forecast_id WHERE f.asset=? ORDER BY t.rowid", (key,)):
            item = checked(body,checksum)
            if item["forecast"] != fid:
                raise ValueError("結算或註記與預測識別碼不符")
            if dest == "history" and (item.get("releaseRef") != entries[fid]["original"].get("modelRelease")
                                      or item["previous"] != (entries[fid][dest][-1]["id"] if entries[fid][dest] else None)):
                raise ValueError("結算的預測版本或修訂鏈不符")
            entries[fid][dest].append(item)
            if dest == "history":
                entries[fid]["state"] = item["state"]
    return entries


def ledger(root, key, now):
    db = catalog.path(root)
    if not db.is_file():
        return []
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True)) as con:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='forecasts'").fetchone():
            return []
        con.execute("BEGIN")
        return list(records(con,key,now).values())


def summarize(entries):
    groups = {}
    for entry in entries:
        f = entry["original"]
        key = tuple(f[k] for k in ("method","version","basis","unit","length","calendar"))
        key += (f.get("assetType","未知"),f.get("regime","未知"),f.get("modelRelease"))
        group = groups.setdefault(key, dict(samples=[], excluded=0, pending=0))
        if entry["state"] == "已結算":
            group["samples"].append(dict(f, **entry["history"][-1]))
        elif entry["state"] in ("排除","逾期缺價"):
            group["excluded"] += 1
        else:
            group["pending"] += 1
    return [dict(method=k[0], version=k[1], basis=k[2], unit=k[3], length=k[4], calendar=k[5],
                 assetType=k[6],regime=k[7],modelRelease=k[8],stats=metrics(v["samples"]), excluded=v["excluded"], pending=v["pending"])
            for k,v in groups.items()]


def append(con, run, version, entry, outcome, created, reason=""):
    previous = entry["history"][-1] if entry["history"] else None
    fid = entry["original"]["id"]
    if previous:
        if all(previous.get(k) == v for k,v in outcome.items() if k != "stamp"):
            return False
        if previous["state"] == "已結算" and (not reason or outcome["state"] != "已結算"):
            raise ValueError("更正須提供原因及可核對的到期行情")
    sid = uuid.uuid4().hex
    parent = previous["id"] if previous else None
    row = dict(outcome, id=sid, forecast=fid, previous=parent, run=run, dataVersion=version,
               created=created, correction=reason, releaseRef=entry['original'].get('modelRelease'))
    insert(con,"settlements",(sid,fid,parent,run,version),row)
    return True


def review(con, run, entry, reason, created, calendar=None):
    fid = entry["original"]["id"]
    rid = catalog.digest([fid,reason,calendar["signature"]] if calendar else [fid,reason])
    if con.execute("SELECT 1 FROM forecast_reviews WHERE id=?", (rid,)).fetchone():
        return False
    payload = dict(id=rid, forecast=fid, run=run, reason=reason, created=created)
    if calendar:
        payload["calendarReview"] = calendar
    insert(con,"forecast_reviews",(rid,fid,run),payload)
    return True
