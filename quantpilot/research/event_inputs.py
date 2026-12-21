"""Versioned, local-only evidence supplements and human labels."""
from contextlib import closing
import json
import sqlite3

from ..quant import catalog
from . import availability, event_stream, industry, sessions
from .quality import day

GROUPS = ("facts","series","indicators","news","coverage")


def read(root,key):
    db = catalog.path(root)
    content, labels = {}, {}
    if db.exists():
        with closing(sqlite3.connect(db.as_uri()+"?mode=ro",uri=True)) as con:
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='signal_inputs'").fetchone():
                record = con.execute("SELECT payload,checksum FROM signal_inputs WHERE asset=? ORDER BY rowid DESC LIMIT 1",
                                     (key,)).fetchone()
                if record:
                    content=json.loads(record[0])
                    if catalog.digest(content)!=record[1]:
                        raise ValueError("事件資料校驗失敗")
                labels=dict(con.execute("SELECT event,label FROM signal_reviews WHERE asset=? ORDER BY rowid",(key,)))
    return content,labels


def validate(doc,key,cutoff):
    if not isinstance(doc,dict) or doc.get("key")!=key or set(doc)-{"key",*GROUPS}:
        raise ValueError("請核對標的及欄位名稱")
    market = key[:2]
    for group in GROUPS:
        rows=doc.get(group,[])
        if not isinstance(rows,list) or len(rows)>5000:
            raise ValueError("每類最多 5,000 筆")
        for row in rows:
            if group=="coverage":
                if not day(row) or row>cutoff or not sessions.verified(row,market):
                    raise ValueError("新聞涵蓋日需為已結束的交易日")
                continue
            if not isinstance(row,dict):
                raise ValueError("資料列須為物件")
            ref=row.get("evidence") if group=="facts" else row
            if not isinstance(ref,dict) or not industry.safe_url(ref.get("url")) or not isinstance(ref.get("source"),str) or not ref["source"].strip():
                raise ValueError("每筆需填來源名稱和 HTTPS 網址")
            if not isinstance(row.get("version_id"),str) or not row["version_id"].strip() or not sessions.local_clock(row.get("historical_available_at"),market):
                raise ValueError("需有版本 ID 及含時區的歷史可得時間")
            if group=="facts":
                if row.get("metric") not in ("revenue","net_income","operating_margin","operating_cash_flow","pe","pb"):
                    raise ValueError("請使用策略支援的財務或估值指標")
                why=availability.reason(row,cutoff,market)
                if why or not day(row.get("period")) or not event_stream.ready(row,market):
                    raise ValueError("財務或估值列無效，"+(why or "請檢查期間和可用時間"))
            elif group=="news":
                if not isinstance(row.get("title"),str) or not row["title"].strip() or not day(row.get("published")) or row["published"]>cutoff:
                    raise ValueError("新聞需有標題和發布日")
                if set(row)-{"title","url","source","published","published_at","kind","official","version_id","historical_available_at"}:
                    raise ValueError("新聞只能包含來源、原始標題、時間、類別、官方標記和版本")
                if type(row.get("official",False)) is not bool or not isinstance(row.get("kind",""),str):
                    raise ValueError("官方標記或新聞分類有誤")
                if not event_stream.ready(dict(row,evidence={"url":row["url"]}),market):
                    raise ValueError("新聞時點無效")
            else:
                if (not day(row.get("period")) or not day(row.get("date")) or not row["period"]<=row["date"]<=cutoff
                        or type(row.get("value")) not in (float,int) or not abs(row["value"])<=1e18):
                    raise ValueError("產業資料須有觀測日、發布日期與有效數值")
                if group=="series" and (industry.quarter(row) is None or row["value"]< -100):
                    raise ValueError("產業營收年增率需有效季末與百分比")
                if not isinstance(row.get("name",""),str):
                    raise ValueError("產業名稱須為文字")
                if group=="indicators" and (row.get("metric") not in event_stream.INDUSTRY
                        or not isinstance(row.get("unit"),str) or not row["unit"].strip()):
                    raise ValueError("請核對產業事件類別及單位")
    catalog.encode(doc)
    return doc


def save(root,key,content=None,labels=None):
    with catalog.execution(root,dict(task="event_evidence",key=key)) as (con,run):
        if content is not None:
            con.execute("INSERT INTO signal_inputs VALUES(?,?,?,?)",
                        (run,key,catalog.encode(content),catalog.digest(content)))
        if labels:
            con.executemany("INSERT INTO signal_reviews VALUES(?,?,?,?)",[(run,key,k,v) for k,v in labels.items()])
