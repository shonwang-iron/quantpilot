"""Transactional schema upgrades and verified copies of the local SQLite catalog."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import uuid

from . import SCHEMA, now, path

VERSION = 5
MIGRATIONS = """
CREATE TABLE IF NOT EXISTS catalog_migrations(
 version INTEGER PRIMARY KEY, previous INTEGER NOT NULL, applied TEXT NOT NULL, backup TEXT
);
"""


def version(con):
    value = con.execute("PRAGMA user_version").fetchone()[0]
    if value > VERSION:
        raise ValueError("研究目錄版本較新，請先更新程式")
    if value < 0:
        raise ValueError("無法辨識研究目錄版本")
    return value


def reader(db):
    return closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=10))


def integrity(con):
    if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite 完整性檢查失敗")
    if con.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("研究目錄外鍵檢查失敗")


def sha256(file):
    digest = hashlib.sha256()
    with file.open("rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(file):
    file = Path(file).resolve()
    meta = json.loads(file.with_suffix(".json").read_text(encoding="utf8"))
    if (not isinstance(meta, dict) or meta.get("format") != "quantpilot.catalog.v1"
            or meta.get("file") != file.name or meta.get("sha256") != sha256(file)):
        raise ValueError("備份名稱或內容校驗不符")
    with reader(file) as con:
        if version(con) != meta.get("schema"):
            raise ValueError("備份版本不符")
        integrity(con)
    return meta


def snapshot(db, reason="manual"):
    """Use SQLite backup, including committed WAL pages. Never copy a live database file."""
    db = Path(db).resolve()
    if not db.is_file():
        raise ValueError("尚未建立研究目錄")
    folder = db.parent / "backups"
    folder.mkdir(exist_ok=True)
    stamp = now()
    name = "catalog-" + stamp[:19].replace(":", "") + "-" + uuid.uuid4().hex[:12]
    file = folder / (name + ".sqlite3")
    with reader(db) as source, tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / file.name
        with closing(sqlite3.connect(stage)) as dest:
            source.backup(dest)
            dest.execute("PRAGMA journal_mode=DELETE")
            revision = version(dest)
            integrity(dest)
        meta = dict(format="quantpilot.catalog.v1", file=file.name, created=stamp,
                    reason=reason, schema=revision, sha256=sha256(stage))
        manifest = stage.with_suffix(".json")
        manifest.write_text(json.dumps(meta, indent=2), encoding="utf8")
        verify(stage)
        # Atomic publication without replacing a previous backup.
        os.link(stage, file)
        os.link(manifest, file.with_suffix(".json"))
    return file


def restore(file, root):
    """Publish to an unused destination only. Never replace a running catalog or its WAL."""
    file = Path(file).resolve()
    meta = verify(file)
    target = path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    if any(Path(str(target) + suffix).exists() for suffix in ("", "-wal", "-shm", "-journal")):
        raise ValueError("目的地已有資料庫或交易檔，請指定全新的目錄")
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        stage = Path(temp) / "verified.sqlite3"
        with file.open("rb") as src, stage.open("xb") as out:
            for chunk in iter(lambda: src.read(1024 * 1024), b""):
                out.write(chunk)
        if sha256(stage) != meta["sha256"]:
            raise ValueError("還原檔案校驗不符")
        with reader(stage) as con:
            integrity(con)
        os.link(stage, target)
    return target


def schema_check(con):
    """Compare the column contract before committing, including legacy tables."""
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(SCHEMA + MIGRATIONS)
        for name, in reference.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            sql = "PRAGMA table_info(" + name + ")"
            if reference.execute(sql).fetchall() != con.execute(sql).fetchall():
                raise ValueError("資料表結構不相容，已取消升級 " + name)


def upgrade(con, db):
    con.execute("PRAGMA foreign_keys=ON")
    if version(con) == VERSION:
        return
    # Keep other writers out while the separate backup connection reads the old snapshot.
    with con:
        con.execute("BEGIN IMMEDIATE")
        old = version(con)
        if old == VERSION:
            return
        existing = con.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone()
        backup = snapshot(db, "migration") if old or existing else None
        # executescript would commit the lock and leave partial changes on failure.
        statement = ""
        for line in (SCHEMA + MIGRATIONS).splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                con.execute(statement)
                statement = ""
        if statement.strip():
            raise ValueError("研究目錄升級腳本不完整")
        schema_check(con)
        con.execute("INSERT INTO catalog_migrations VALUES (?,?,?,?)",
                    (VERSION, old, now(), backup.name if backup else None))
        con.execute(f"PRAGMA user_version={VERSION}")
        integrity(con)


def migrate(root):
    db = path(root)
    if not db.is_file():
        raise ValueError("尚未建立研究目錄，首次研究時會自動初始化")
    with closing(sqlite3.connect(db.as_uri()+"?mode=rw", uri=True, timeout=10)) as con:
        upgrade(con, db)
    return status(root)


def status(root):
    db = path(root)
    result = dict(current=None, target=VERSION, pending=False, latest=None)
    if not db.is_file():
        return result
    with reader(db) as con:
        current = version(con)
    recent = max((db.parent / "backups").glob("catalog-*.json"), key=lambda p:p.stat().st_mtime_ns, default=None)
    return dict(result, current=current, pending=current < VERSION,
                latest=recent.with_suffix(".sqlite3").name if recent else None)
