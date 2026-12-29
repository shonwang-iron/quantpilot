"""Portable archives are exercised only against disposable local workspaces."""
from contextlib import closing
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from quantpilot.quant import catalog
from quantpilot.quant.catalog import frozen, recovery
from quantpilot.research import backtests, event_inputs, portable, transfer, workspace
from tests.test_research_history import document

KEY, STAMP = "TW-2330", "20261218T210000000000Z"


def changed(archive, edit):
    with ZipFile(archive) as source:
        files = {n:source.read(n) for n in source.namelist()}
    manifest = json.loads(files.pop(portable.MANIFEST))
    edit(manifest,files)
    out = BytesIO()
    with ZipFile(out,"w") as dest:
        for name, payload in files.items():
            dest.writestr(name,payload)
        raw = catalog.encode(manifest).encode()
        dest.writestr(portable.MANIFEST,raw)
        dest.comment = hashlib.sha256(raw).hexdigest().encode()
    return out


class TransferTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()/"research_output"
        self.folder = self.home/KEY/STAMP
        self.folder.mkdir(parents=True)
        self.original = document()
        (self.folder/"report.json").write_text(json.dumps(self.original),encoding="utf8")
        (self.folder/"dashboard.html").write_text("<main>測試</main>",encoding="utf8")
        (self.folder/"manual-test.json").write_text('{"answer":"test"}',encoding="utf8")
        (self.folder.parent/"state.json").write_text(json.dumps(dict(latest_stamp=STAMP,formal_thesis="original")))
        workspace.watchlist(self.home,dict(action="add",symbol="0050"))
        self.manager = transfer.Environments(self.home)

    def export(self,browser=None):
        stream = BytesIO()
        portable.export(self.home,stream,browser)
        return stream

    def trial(self,stream):
        plan = self.manager.receive(stream)
        self.assertEqual(self.manager.active,transfer.HOME)
        self.assertFalse(self.manager.base.exists())
        return self.manager.receive(stream,plan["signature"])

    def test_migration_only_on_copy_and_reopen_evidence_and_backtest(self):
        obj=dict(asset=self.original["asset"],stamp=STAMP,key=KEY,data=self.original["research"]["data"])
        version=frozen.remember(self.home,obj)
        event_inputs.save(self.home,KEY,dict(key=KEY,news=[],facts=[]))
        with catalog.execution(self.home,dict(task="test")) as (con,run):
            result=catalog.archive(con,catalog.encode(dict(stamp=STAMP,key=KEY)).encode())
            con.execute("INSERT INTO web_backtests VALUES(?,?,?,?,?,?)",(run,version,KEY,result,"original",catalog.now()))
        db=catalog.path(self.home)
        with closing(sqlite3.connect(db)) as con:
            # v4 predates migration history and the forward journal.
            con.execute("DROP TABLE catalog_migrations")
            con.execute("DROP TABLE forward_log")
            con.execute("PRAGMA user_version=4")
            con.execute("PRAGMA journal_mode=WAL")
            with con:
                con.execute("UPDATE web_backtests SET title='WAL'")
            out=self.export({"qp:theme":"dark"})
            self.assertEqual(recovery.version(con),4)
        trial=self.trial(out)
        self.assertEqual(trial["counts"]["reports"],1)
        switch=dict(id=trial["id"],current="original",confirm=True)
        with self.assertRaises(ValueError):
            self.manager.activate(dict(switch,confirm=False))
        with self.assertRaises(ValueError):
            self.manager.activate(dict(switch,current="stale"))
        response=self.manager.activate(dict(switch,preferences=True))
        self.assertEqual(response["preferences"],{"qp:theme":"dark"})
        env=transfer.Environments(self.home)
        self.assertNotEqual(env.root,self.home)
        self.assertEqual(workspace.watchlist(env.root),["0050"])
        self.assertEqual(workspace.summary(env.root/KEY/STAMP)["type"],"股票")
        self.assertTrue((env.root/KEY/STAMP/"manual-test.json").is_file())
        self.assertEqual(event_inputs.read(env.root,KEY)[0]["key"],KEY)
        legacy = backtests.saved(env.root,"open",dict(run=run))
        self.assertEqual(legacy["title"],"WAL")
        self.assertTrue(legacy["legacyOnly"])
        self.assertEqual(legacy["legacyVersion"],version)
        self.assertNotIn("family",legacy)
        with self.assertRaisesRegex(ValueError,"舊版紀錄"):
            backtests.saved(env.root,"teaching",dict(run=run))
        with recovery.reader(catalog.path(env.root)) as con:
            self.assertEqual(frozen.read(con,version),obj)
            self.assertEqual(recovery.version(con),recovery.VERSION)
        workspace.watchlist(env.root,dict(action="add",symbol="AAPL"))
        env.activate(dict(current=trial["id"],id="original",confirm=True))
        self.assertEqual(transfer.Environments(self.home).root,self.home)
        self.assertEqual(workspace.watchlist(self.home),["0050"])
        self.assertEqual(json.loads((self.folder.parent/"state.json").read_text())["formal_thesis"],"original")
        self.assertIsNone(env.activate(switch)["preferences"])
        self.assertEqual(workspace.watchlist(env.root),["0050","AAPL"])

    def test_no_credentials_cache_or_browser_data_by_default(self):
        (self.home/".env").write_text("API_KEY=should-not-export")
        (self.home/"sources.json").write_text(json.dumps(dict(name="allowed",apiKey="should-not-export",
                  url="https://example.test/api?token=should-not-export",headers={"Authorization":"hidden"})))
        (self.folder/"cookies.json").write_text("should-not-export")
        with ZipFile(self.export()) as archive:
            self.assertNotIn(portable.PREFS,archive.namelist())
            self.assertEqual(json.loads(archive.read("research_output/sources.json")),{"name":"allowed"})
            self.assertFalse(any(b"should-not-export" in archive.read(n) for n in archive.namelist()))
        with self.assertRaises(ValueError):
            self.export({"unrelated":"password"})
        (self.folder/"manual-test.json").write_text('{"answer":"Authorization: Bearer secret-value"}')
        with self.assertRaisesRegex(ValueError,"密鑰"):
            self.export()

    def test_current_research_evidence_roundtrip(self):
        report=self.original
        data=report["research"]["data"]
        ref=data["sources"][0]
        raw=b"offline price evidence"
        with catalog.execution(self.home,dict(task="research")) as run:
            report["manifest"]=catalog.record(run,KEY,STAMP,data,{"prices":(data["prices"],ref)},
                [ref],{ref["url"]:raw},"fixture",12,[])
            run[0].commit()
        (self.folder/"report.json").write_text(json.dumps(report),encoding="utf8")
        trial=self.trial(self.export())
        with recovery.reader(catalog.path(trial["root"])) as con:
            self.assertEqual(con.execute("SELECT raw FROM sources").fetchone()[0],hashlib.sha256(raw).hexdigest())
        with closing(sqlite3.connect(catalog.path(self.home))) as con:
            with con:
                con.execute("UPDATE sources SET metadata='{}'")
        with self.assertRaisesRegex(ValueError,"來源版本"):
            self.export()

    def test_secret_in_database_stops_packaging(self):
        with catalog.execution(self.home,dict(OPENAI_API_KEY="do-not-export")):
            pass
        with self.assertRaisesRegex(ValueError,"密鑰"):
            self.export()

    def test_damaged_unsafe_missing_newer_and_low_space(self):
        out=self.export()
        for change in (lambda doc,f:doc.update(schema=999),lambda doc,f:doc.update(app="99.0.0"),
                       lambda doc,f:f.update({"../escape":"bad"}),lambda doc,f:f.update({"C:/file":"bad"}),
                       lambda doc,f:f.pop(portable.DB),lambda doc,f:f.update({portable.DB:bytes(len(f[portable.DB]))})):
            with self.assertRaises(ValueError):
                self.manager.receive(changed(out,change))
        plan=self.manager.receive(out)
        with self.assertRaises(ValueError):
            self.manager.receive(out,"not-the-same-file")
        with patch("quantpilot.research.portable.shutil.disk_usage") as disk:
            disk.return_value.free=1
            with self.assertRaisesRegex(ValueError,"空間不足"):
                self.manager.receive(out,plan["signature"])
        self.assertFalse(self.manager.base.exists())
        self.assertEqual(self.manager.root,self.home)

    def test_missing_report_page_despite_valid_zip_checksums(self):
        def delete_page(doc,files):
            name=next(n for n in files if n.endswith("dashboard.html"))
            files.pop(name)
            doc["files"]=[f for f in doc["files"] if f["path"]!=name]
        corrupt=changed(self.export(),delete_page)
        with self.assertRaisesRegex(ValueError,"報告頁面"):
            self.trial(corrupt)
        self.assertEqual(len(self.manager.status()["choices"]),1)
        self.assertTrue((self.folder/"dashboard.html").is_file())

    def test_tampered_trial_cannot_be_activated(self):
        trial=self.trial(self.export())
        (Path(trial["root"])/"watchlist.json").write_text("[]")
        with self.assertRaisesRegex(ValueError,"變更"):
            self.manager.activate(dict(current="original",confirm=True,id=trial["id"]))
        self.assertEqual(self.manager.active,"original")

    def test_exchange_limits_scope_and_retains_leading_zeroes(self):
        asset=dict(self.original["asset"],symbol="0050",type="ETF")
        path=self.home/"TW-0050"/STAMP
        path.mkdir(parents=True)
        (path/"report.json").write_text(json.dumps(document(asset)))
        data=transfer.exchange(self.home,dict(key="TW-0050",stamp=STAMP,start="2025-07-31",
                              end="2025-08-04",kinds=["prices"]))
        self.assertFalse(data["restorable"])
        self.assertEqual(data["key"],"TW-0050")
        self.assertEqual(list(data["data"]),["prices"])
        self.assertEqual([r["date"] for r in data["data"]["prices"]],["2025-07-31","2025-08-04"])
