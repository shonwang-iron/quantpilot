"""Consistent, portable copies. Migration and compaction only touch the staged copy."""
from contextlib import closing, contextmanager
import hashlib
import json
import re
import sqlite3
import zlib

from ..quant import catalog
from ..infra import migration
from ..quant.catalog import recovery
from ..quant.tracking import journal

# Stop instead of rewriting signed reports, immutable evidence or ledger entries.
SECRET = re.compile(
    r"""(?ix)(?:[?&_]|["']|\b)(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|
    password|passwd|authorization|private[_-]?key|auth[_-]?token|secret[_-]?key|cookie|token|secret)
    ["']?\s*[=:]\s*["']?(?!null\b|false\b)[^"'&\s,}<>]{3,}
    | [?&](?:key|signature|sig)=[^&#\s"']{6,}
    | \bBearer\s+[a-z0-9_.=-]{8,} | \bsk-[a-z0-9_-]{16,}
    | -----BEGIN\s+.*PRIVATE\s+KEY----- | https?://[^/\s:]+:[^/\s@]+@""")
TABLES = ("runs", "web_backtests", "frozen_inputs", "forecasts", "settlements",
          "forward_log", "signal_inputs", "observations", "sources")


def check_text(value):
    if SECRET.search(value):
        raise ValueError("內容疑似含密鑰或登入憑證，已停止封裝或還原。請先核對來源或重新取得不含憑證的資料。")


@contextmanager
def consistent(root, dest):
    """Serialize with CLI writers too. Do not create a catalog in the original environment."""
    db = catalog.path(root)
    if db.resolve()!=db or db.is_symlink():
        raise ValueError("資料庫路徑不可連結至其他位置")
    with closing(sqlite3.connect(dest)) as copy:
        if db.exists():
            with closing(sqlite3.connect(db.as_uri()+"?mode=rw", uri=True, timeout=2)) as guard:
                guard.execute("BEGIN IMMEDIATE")
                with recovery.reader(db) as source:
                    recovery.version(source)
                    source.backup(copy)
                finish(copy, dest)
                yield
        else:
            finish(copy, dest)
            yield
            if db.exists():
                raise ValueError("研究目錄已變動，請重新備份")


def finish(copy, dest):
    copy.execute("PRAGMA journal_mode=DELETE")
    recovery.upgrade(copy, dest)
    if copy.execute("SELECT 1 FROM runs WHERE status='running' LIMIT 1").fetchone():
        raise ValueError("資料庫有未完成的執行紀錄，請先核對工作狀態")
    copy.execute("VACUUM")


def check_object(payload, expected):
    decoder = zlib.decompressobj()
    raw = decoder.decompress(payload, 128*1024**2)
    if not decoder.eof or decoder.unused_data or hashlib.sha256(raw).hexdigest()!=expected:
        raise ValueError("資料庫內的來源證據損壞或過大")
    check_text(raw.decode("utf8", errors="ignore"))
    return raw


def contract(con):
    recovery.schema_check(con)
    with closing(sqlite3.connect(":memory:")) as ref:
        ref.executescript(catalog.SCHEMA+recovery.MIGRATIONS)
        def definitions(db):
            return {(kind,name):" ".join(sql.split()) for kind,name,sql in db.execute(
                "SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL")}
        if definitions(ref)!=definitions(con):
            raise ValueError("資料庫含未知或不相容的結構")


def counts(db):
    if not db.exists():
        return dict.fromkeys(TABLES,0)
    with recovery.reader(db) as con:
        con.execute("BEGIN")
        tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {name:con.execute(f"SELECT count(*) FROM {name}").fetchone()[0] if name in tables else 0
                for name in TABLES}


def validate(db, reports):
    """Validate internal evidence links and content-addressed objects too."""
    with recovery.reader(db) as con:
        con.execute("PRAGMA trusted_schema=OFF")
        if recovery.version(con)!=recovery.VERSION:
            raise ValueError("備份資料庫版本不相容")
        contract(con)
        recovery.integrity(con)
        for table, in con.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            if table=="objects":
                continue
            for row in con.execute('SELECT * FROM "' + table + '"'):
                for value in row:
                    if isinstance(value, str):
                        check_text(value)
        structured = set()
        for table, column in (("frozen_inputs","version"),("web_backtests","result_id"),
                              ("ledgers","result_id"),("forecast_studies","result")):
            structured.update(r[0] for r in con.execute(f"SELECT {column} FROM {table}"))
        for ident, compressed in con.execute("SELECT id,content_zlib FROM objects"):
            raw = check_object(compressed, ident)
            if ident in structured:
                doc = json.loads(raw)
                if not isinstance(doc,dict) or catalog.digest(doc)!=ident:
                    raise ValueError("凍結資料、回測或預測結果校驗失敗")
        migration.verify_runs(con, reports)
        for asset, stamp in con.execute("SELECT asset,stamp FROM frozen_inputs"):
            if (asset,stamp) not in reports:
                raise ValueError("凍結版本缺少對應研究報告")
        for asset,lane in con.execute("SELECT DISTINCT asset,lane FROM forward_log"):
            journal.records(con,asset,lane)
        for table in ("signal_inputs","forecasts","settlements","forecast_reviews"):
            for payload, checksum in con.execute(f"SELECT payload,checksum FROM {table}"):
                if catalog.digest(json.loads(payload))!=checksum:
                    raise ValueError("事件或預測紀錄校驗失敗")
        for version,metadata,raw in con.execute("SELECT version,metadata,raw FROM sources"):
            source = json.loads(metadata)
            if catalog.digest(source)!=version or source.get("raw")!=raw:
                raise ValueError("研究證據與來源版本不符")
        for ident, body in con.execute("SELECT id,manifest FROM datasets"):
            info = json.loads(body)
            if (catalog.digest(info)!=ident or not con.execute("SELECT 1 FROM objects WHERE id=?",
                    (info["versions"]["input"],)).fetchone()):
                raise ValueError("研究證據清單不完整")
            for source in info["sources"]:
                if not con.execute("SELECT 1 FROM sources WHERE version=?", (source["version"],)).fetchone():
                    raise ValueError("找不到清單指定的來源")
        paths = {f"{asset}/{stamp}/report.json" for asset,stamp in reports}
        for location, in con.execute("SELECT result FROM runs WHERE dataset IS NOT NULL AND status='success'"):
            if location not in paths:
                raise ValueError("研究資料庫指向不存在的報告")
        for (asset,stamp), manifest in reports.items():
            if manifest and manifest.get("run"):
                row = con.execute("SELECT dataset,result FROM runs WHERE id=? AND asset=?",
                                  (manifest["run"],asset)).fetchone()
                if row!=(manifest.get("dataset"),f"{asset}/{stamp}/report.json"):
                    raise ValueError("報告與資料庫執行紀錄不符")
        return {table:con.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in TABLES}
