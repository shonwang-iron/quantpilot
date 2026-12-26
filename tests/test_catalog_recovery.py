"""Exercise only temporary databases, including legacy and WAL journals."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from quantpilot.quant import catalog
from quantpilot.quant.catalog import recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = catalog.path(self.root)
        self.db.parent.mkdir()

    def legacy(self, version=4):
        with closing(sqlite3.connect(self.db)) as con:
            con.executescript("CREATE TABLE prior(id INTEGER); INSERT INTO prior VALUES(1);"
                              f"PRAGMA user_version={version};")

    def test_upgrade_backup_restore_and_repeat(self):
        self.assertIsNone(recovery.status(self.root)["current"])
        self.assertFalse(self.db.exists())
        self.legacy()
        self.assertTrue(recovery.status(self.root)["pending"])
        result = recovery.migrate(self.root)
        self.assertEqual(result["current"], recovery.VERSION)
        self.assertEqual(recovery.migrate(self.root), result)
        file = self.db.parent / "backups" / result["latest"]
        self.assertEqual(recovery.verify(file)["schema"], 4)
        dest = self.root / "recovered"
        saved = recovery.restore(file, dest)
        with recovery.reader(saved) as con:
            self.assertEqual(recovery.version(con), 4)
            self.assertEqual(con.execute("SELECT * FROM prior").fetchall(), [(1,)])
            self.assertIsNone(con.execute("SELECT name FROM sqlite_master WHERE name='runs'").fetchone())
        with self.assertRaisesRegex(ValueError, "已有"):
            recovery.restore(file, self.root)
        self.assertEqual(recovery.migrate(dest)["current"], recovery.VERSION)

    def test_failure_cannot_change_source(self):
        self.legacy()
        with patch.object(recovery, "snapshot", side_effect=OSError("full")), self.assertRaises(OSError):
            recovery.migrate(self.root)
        with patch.object(recovery, "schema_check", side_effect=ValueError("incompatible")), self.assertRaises(ValueError):
            recovery.migrate(self.root)
        with recovery.reader(self.db) as con:
            self.assertEqual(recovery.version(con), 4)
            self.assertEqual(con.execute("SELECT name FROM sqlite_master").fetchall(), [("prior",)])
        self.assertEqual(len(list((self.db.parent / "backups").glob("*.sqlite3"))), 1)

    def test_unknown_newer_version_is_not_downgraded(self):
        self.legacy(100)
        before = self.db.read_bytes()
        with self.assertRaisesRegex(ValueError, "較新"), catalog.execution(self.root, {}):
            self.fail("must not execute")
        self.assertEqual(self.db.read_bytes(), before)

    def test_snapshot_wal_corruption_and_sidecar_guard(self):
        self.legacy()
        with closing(sqlite3.connect(self.db)) as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("INSERT INTO prior VALUES (2)")
            con.commit()
            file = recovery.snapshot(self.db)
        with recovery.reader(file) as con:
            self.assertEqual(con.execute("SELECT count(*) FROM prior").fetchone(), (2,))
        dest = self.root / "restore"
        target = catalog.path(dest)
        target.parent.mkdir(parents=True)
        Path(str(target)+"-wal").touch()
        with self.assertRaisesRegex(ValueError, "已有"):
            recovery.restore(file, dest)
        with file.open("ab") as stream:
            stream.write(b"corrupt")
        with self.assertRaisesRegex(ValueError, "校驗"):
            recovery.restore(file, self.root / "new")
        self.assertFalse(catalog.path(self.root / "new").exists())

    def test_backup_of_paper_journal_replays_after_restore(self):
        from quantpilot.quant.tracking import journal
        with catalog.execution(self.root, {}):
            pass
        self.assertIsNone(recovery.status(self.root)["latest"])
        event = journal.commit(self.root, "TW-2330", "paper", None, lambda con, rows: dict(note="保留"))
        copy = self.root / "copy"
        recovery.restore(recovery.snapshot(self.db), copy)
        self.assertEqual(journal.load(copy, "TW-2330", "paper")[0]["id"], event)
        with closing(sqlite3.connect(catalog.path(copy))) as con:
            with self.assertRaises(sqlite3.IntegrityError):
                con.execute("DELETE FROM forward_log")
