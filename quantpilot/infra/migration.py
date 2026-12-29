"""Offline portable contracts. Only the disposable trial copy may be upgraded."""
from contextlib import closing
import json
import shutil
import sqlite3
import zlib
import tempfile
from pathlib import Path

from ..domain import indicators, manifest, price_basis, sessions
from ..quant import catalog
from ..quant.catalog import recovery

LEGACY = "quantpilot.portable.v1"
FORMAT = "quantpilot.portable.v2"


def configuration():
    return dict(calendar=sessions.VERSION, indicator=indicators.VERSION, price=price_basis.VERSION,
                runManifest=1, api=2)


def check(doc, versions):
    if not isinstance(doc, dict):
        raise ValueError("備份清單格式無效")
    legacy = doc.get("format") == LEGACY
    fields = {"format", "created", "app", "schema", "counts", "excluded", "files"}
    if not legacy:
        fields.add("contracts")
    if (set(doc) != fields or doc["format"] not in (LEGACY, FORMAT)
            or doc["app"] not in versions or type(doc["schema"]) is not int
            or doc["schema"] not in ((4, recovery.VERSION) if legacy else (recovery.VERSION,))):
        raise ValueError("備份版本不相容，請先核對程式與結構版本")
    if not legacy:
        contracts = doc["contracts"]
        expected = configuration()
        if (not isinstance(contracts, dict) or not isinstance(contracts.get("calendar"), str)
                or not 0 < len(contracts["calendar"]) <= 128 or
                catalog.digest(contracts) != catalog.digest(dict(expected, calendar=contracts["calendar"]))):
            raise ValueError("無法辨認備份的研究規則版本")


def upgrade_copy(stage, relative, doc):
    db = stage / relative
    with recovery.reader(db) as con:
        con.execute("PRAGMA trusted_schema=OFF")
        if recovery.version(con) != doc["schema"]:
            raise ValueError("資料庫結構版本與備份清單不符")
        if doc["schema"] == recovery.VERSION:
            return
        # Only the known pre-journal layout can enter migration.
        with closing(sqlite3.connect(":memory:")) as ref:
            ref.executescript(catalog.SCHEMA)
            def definitions(conn):
                return {(kind, name): " ".join(sql.split()) for kind, name, sql in conn.execute(
                    "SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL")}
            ref.execute("DROP TABLE forward_log")  # Also remove its index and triggers in memory.
            if definitions(con) != definitions(ref):
                raise ValueError("不支援的舊版資料庫結構")
    with tempfile.TemporaryDirectory(dir=stage.parent) as folder:
        copy = Path(folder) / "catalog.sqlite3"
        shutil.copyfile(db, copy)
        with closing(sqlite3.connect(copy)) as con:
            con.execute("PRAGMA trusted_schema=OFF")
            recovery.upgrade(con, copy)
        copy.replace(db)


def trial_manifest(stage, doc, relative):
    entries = [dict(item) for item in doc["files"]]
    db = stage / relative
    for row in entries:
        if row["path"] == relative:
            row.update(size=db.stat().st_size, sha256=recovery.sha256(db))
    return dict(doc, files=entries, schema=recovery.VERSION, format=FORMAT,
                contracts=doc.get("contracts", configuration()))


def verify_runs(con, reports):
    """Old reports have no runManifest. Never manufacture one for them."""
    for settings, in con.execute("SELECT settings FROM runs"):
        record = json.loads(settings)
        if "runManifest" in record:
            manifest.read(record)
    for item in reports.values():
        if not item or "runManifest" not in item:
            continue
        spec = manifest.read(item)
        row = con.execute("SELECT settings FROM runs WHERE id=?", (item.get("run"),)).fetchone()
        if not row or spec != json.loads(row[0]).get("runManifest") or spec.get("inputs") != item.get("versions"):
            raise ValueError("報告與執行清單不符")
    for table in ("ledgers", "web_backtests"):
        for settings, blob in con.execute(
                f"SELECT r.settings,o.content_zlib FROM {table} t JOIN runs r ON r.id=t.run_id "
                "JOIN objects o ON o.id=t.result_id"):
            # transfer_catalog has already size-checked and verified this exact object.
            report = json.loads(zlib.decompress(blob))
            stored = json.loads(settings).get("runManifest")
            if (stored is not None or "runManifest" in report) and manifest.read(report) != stored:
                raise ValueError("回測結果與執行清單不符")
