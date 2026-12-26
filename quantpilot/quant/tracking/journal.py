"""Local append-only paper and validation journals. Reads never create a database."""
from contextlib import closing
import json
import sqlite3

from .. import catalog


def records(con, key, lane):
    rows, previous = [], None
    for ident, parent, run, payload in con.execute(
            "SELECT id,previous,run_id,payload FROM forward_log WHERE asset=? AND lane=? ORDER BY rowid",
            (key, lane)):
        row = json.loads(payload)
        if (catalog.digest(row) != ident or parent != previous or row.get("previous") != previous
                or (row.get("key"), row.get("lane"), row.get("run")) != (key, lane, run)):
            raise ValueError("前向紀錄版本或內容校驗失敗")
        rows.append(dict(row, id=ident))
        previous = ident
    return rows


def load(root, key, lane):
    db = catalog.path(root)
    if not db.is_file():
        return []
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True)) as con:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='forward_log'").fetchone():
            return []
        return records(con, key, lane)


def head(rows):
    return rows[-1]["id"] if rows else None


def commit(root, key, lane, expected, build):
    """Check the displayed revision and recompute under a write lock before appending."""
    with catalog.execution(root, dict(task=lane, key=key)) as (con, run):
        con.execute("BEGIN IMMEDIATE")
        rows = records(con, key, lane)
        if expected != head(rows):
            raise ValueError("前向紀錄已變更，請重新整理")
        event = dict(build(con, rows), key=key, lane=lane, run=run, previous=expected)
        ident = catalog.digest(event)
        con.execute("INSERT INTO forward_log VALUES (?,?,?,?,?,?)",
                    (ident, key, lane, expected, run, catalog.encode(event)))
        con.execute("UPDATE runs SET asset=?, result=? WHERE id=?", (key, ident, run))
    return ident
