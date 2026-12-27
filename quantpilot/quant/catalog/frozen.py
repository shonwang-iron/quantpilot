"""Content-addressed local research inputs and offline run artifacts."""
from contextlib import closing
from datetime import timezone, datetime
import json
import sqlite3
import zlib

from . import archive, digest, encode, execution, path


def remember(root, packet, *, verify=False):
    key, stamp = packet["key"], packet["stamp"]
    with execution(root, {"task": "freeze", "key": key, "stamp": stamp}) as (con, run):
        version = archive(con, encode(packet).encode())
        con.execute("INSERT OR IGNORE INTO frozen_inputs VALUES (?,?,?,?,?)",
                    (version, key, stamp, run, datetime.now(timezone.utc).isoformat()))
        if verify:
            # Verify before the transaction commits so a bad object cannot become a version.
            read(con, version)
    return version


def versions(root, key):
    db = path(root)
    if not db.exists():
        return []
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True)) as con:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='frozen_inputs'").fetchone():
            return []
        return [dict(version=v, stamp=s, created=t) for v, s, t in con.execute(
            "SELECT version, stamp, created FROM frozen_inputs WHERE asset=? ORDER BY created DESC LIMIT 30", (key,))]


def read(con, version):
    row = con.execute("SELECT content_zlib FROM frozen_inputs JOIN objects ON id=version WHERE version=?",
                      (version,)).fetchone()
    if not row:
        raise ValueError("找不到指定的凍結版本")
    try:
        obj = json.loads(zlib.decompress(row[0]))
        if digest(obj) != version:
            raise ValueError("凍結版本校驗不符")
    except (zlib.error, UnicodeError, ValueError) as exc:
        raise ValueError("凍結版本校驗失敗") from exc
    return obj
