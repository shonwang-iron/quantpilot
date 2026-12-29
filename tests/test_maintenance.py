"""Maintenance never downloads, writes a study or accepts caller-selected deletion paths."""
from datetime import datetime, timedelta, timezone
import json
import unittest
from unittest.mock import patch

from quantpilot.quant import catalog
from quantpilot.quant.catalog import recovery
from quantpilot.research import data_tasks, maintenance, providers, task_cleanup, transfer, ui
from tests import test_data_tasks as tasks, test_research_ui as web, test_source_manager as sources


class ProfileTests(unittest.TestCase):
    setUp = sources.SourceTests.setUp
    call = sources.SourceTests.call
    local = sources.SourceTests.local
    enable = sources.SourceTests.enable

    def test_retrieval_counts_drift_expiry_and_import_reference(self):
        self.call("save",config=dict(sources.LOCAL,frequency="每日"))
        self.local()
        self.enable()
        saved = self.call("confirm",confirm=True)["saved"]
        self.local(sources.TABLE.replace("淨值","value"))
        with self.assertRaises(ValueError):
            self.local("")
        item = self.manager.load()["sources"][self.current["id"]]
        last = datetime.fromisoformat(item["lastSuccess"])
        self.assertEqual(maintenance.freshness(item,last+timedelta(hours=23)),"期限內")
        r = maintenance.profile(item,last+timedelta(days=1))
        self.assertEqual((r["fetches"],r["received"],r["successes"]),(3,2,1))
        self.assertIn("已過期",r["alerts"])
        self.assertIn("格式異動",r["alerts"])
        self.assertEqual(r["change"]["removed"],["淨值"])
        batch, = maintenance.imports(self.root,[r],{saved["version"]:["test"]})
        self.assertEqual(batch["reports"],["test"])
        self.assertEqual(batch["source"],r["id"])
        self.assertNotIn("content",batch)

    def test_fetch_stats_exclude_cache_secrets_and_empty_responses(self):
        client = providers.Client(approval=providers.policy.Approval(True))
        url = "https://www.twse.com.tw/secret?key=private"
        with patch.object(providers.policy, "open_request") as get:
            get.return_value.__enter__.return_value.read.side_effect = [b"ok", b"", OSError()]
            client.get(url)
            client.get(url)
            client.get(url + "2")
            with self.assertRaises(OSError):
                client.get(url + "3")
            self.assertEqual(get.call_count, 3)
        row = client.fetch_stats["www.twse.com.tw"]
        self.assertEqual((row["attempts"], row["received"]), (3, 1))
        self.assertTrue(row["lastReceived"])
        self.assertNotIn("secret", str(client.fetch_stats))
        self.assertNotIn("private", str(client.fetch_stats))

    def test_manual_and_legacy_do_not_invent_success(self):
        self.call("save",config=sources.LOCAL)
        item = self.manager.load()["sources"][self.current["id"]]
        for k in ("received","fetches","observed"):
            item.pop(k)
        row = maintenance.profile(dict(item,attempts=3,successes=2),datetime.now(timezone.utc))
        self.assertEqual(row["fetches"],0)
        self.assertEqual(row["freshness"],"手動，無期限")


class CleanupTests(unittest.TestCase):
    setUp = tasks.DataTaskTests.setUp
    get = tasks.DataTaskTests.get
    start = tasks.DataTaskTests.start
    finish = tasks.DataTaskTests.finish

    def duplicates(self):
        doc = transfer.exchange(self.root,dict(tasks.ITEM,**tasks.OPTIONS))
        row = dict(name="a.json",content=json.dumps(doc))
        self.start([row,row],"import")
        self.assertEqual(self.finish()["counts"]["skipped"],2)
        self.gate = task_cleanup.Cleanup()
        self.dir = self.center.folder(self.ident)
        self.entries = ui.maintenance_entries(self.root)
        self.data = self.gate.exchange(self.center,self.entries,dict(op="preview"))
        self.assertEqual(len(self.data["rows"]),1)
        return dict(op="clean",token=self.data["token"],confirm=True)

    def test_confirm_once_results_and_report_stay_intact(self):
        before = self.report.read_bytes()
        req = self.duplicates()
        old = self.get("result",index=1)
        for bad in [dict(req,confirm=1),dict(req,path="../x"),dict(req,token="bad")]:
            with self.assertRaises(ValueError):
                self.gate.exchange(self.center,self.entries,bad)
        self.assertTrue((self.dir/"1.input").exists())
        result = self.gate.exchange(self.center,self.entries,req)
        self.assertEqual(result["removed"],1)
        self.assertTrue((self.dir/"0.input").exists())
        self.assertFalse((self.dir/"1.input").exists())
        self.assertEqual(self.report.read_bytes(),before)
        self.assertEqual(old,self.get("result",index=1))
        with self.assertRaises(ValueError):
            self.gate.exchange(self.center,self.entries,req)
        self.assertFalse(task_cleanup.candidates(self.center,self.entries))

    def test_reference_appearing_after_preview_blocks_cleanup(self):
        req = self.duplicates()
        report = transfer.load(self.report)
        report["inputHash"]=self.data["rows"][0]["digest"]
        transfer.write_atomic(self.report,report)
        with self.assertRaises(ValueError):
            self.gate.exchange(self.center,self.entries,req)
        self.assertTrue((self.dir/"1.input").exists())

    def test_incomplete_snapshot_blocks_cleanup(self):
        req = self.duplicates()
        self.report.with_name("dashboard.html").unlink()
        with self.assertRaisesRegex(ValueError, "無法核對引用"):
            self.gate.exchange(self.center, ui.maintenance_entries(self.root), req)
        self.assertTrue((self.dir / "1.input").exists())

    def test_archived_source_blocks_cleanup(self):
        req = self.duplicates()
        with catalog.execution(self.root, dict(task="test")) as (con, _):
            raw = catalog.archive(con, (self.dir / "1.input").read_bytes())
            dataset = dict(asset="TW-2330", sources=[dict(raw=raw, version="v1")])
            con.execute("INSERT INTO datasets VALUES (?,?)", (catalog.digest(dataset), catalog.encode(dataset)))
        with self.assertRaisesRegex(ValueError, "已改變"):
            self.gate.exchange(self.center, self.entries, req)
        self.assertTrue((self.dir / "1.input").exists())

    def test_change_to_kept_copy_invalidates_confirmation(self):
        req = self.duplicates()
        (self.dir/"0.input").write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.gate.exchange(self.center,self.entries,req)
        self.assertTrue((self.dir/"1.input").exists())

    def test_environment_change_invalidates_confirmation(self):
        req = self.duplicates()
        other = data_tasks.TaskCenter(self.root / "other")
        with self.assertRaisesRegex(ValueError, "切換環境"):
            self.gate.exchange(other, [], req)
        self.assertTrue((self.dir / "1.input").exists())

    def test_expiry_and_protected_task_states(self):
        req = self.duplicates()
        with patch.object(task_cleanup.time,"monotonic",return_value=10**12),self.assertRaises(ValueError):
            self.gate.exchange(self.center,self.entries,req)
        job = self.center.read(self.ident)
        for change in [dict(state="cancelled"),dict(state="paused"),dict(archived=True),dict(kind="repair")]:
            self.center.save(dict(job,**change))
            self.assertFalse(task_cleanup.candidates(self.center,self.entries))
        self.assertTrue((self.dir/"1.input").exists())


class MaintenanceApiTests(unittest.TestCase):
    setUp = web.UITests.setUp
    tearDown = web.UITests.tearDown
    request = web.UITests.request
    post = web.UITests.post
    path = "/api/maintenance"

    def test_token_busy_and_read_only_empty_inventory(self):
        self.assertEqual(self.request("POST",self.path,dict(op="clean"))[0],403)
        with self.server.source_lock:
            self.assertEqual(self.post(self.path,dict(op="inventory"))[0],400)
        for op in ("inventory","verify","preview"):
            self.assertEqual(self.post(self.path,dict(op=op))[0],200)
        self.assertFalse(catalog.path(self.root).exists())
        self.assertEqual(self.post(self.path,dict(op="clean",confirm=True))[0],400)

    def test_source_origins_version_change_and_backup_integrity(self):
        with catalog.execution(self.root,dict(task="test")) as (con,_):
            raw = catalog.archive(con,b'{"a":1}')
            for i in (1,2):
                stamp = f"2025040{i}T000000000000Z"
                folder = self.root/"TW-2330"/stamp
                folder.mkdir(parents=True)
                meta = dict(title="行情",raw=raw,obtained=stamp,url="https://example.org/raw")
                version = catalog.digest(meta)
                con.execute("INSERT INTO sources VALUES (?,?,?)",(version,catalog.encode(meta),raw))
                dataset = dict(asset="TW-2330",versions=dict(prices=str(i)),sources=[dict(meta,version=version)])
                key = catalog.digest(dataset)
                con.execute("INSERT INTO datasets VALUES (?,?)",(key,catalog.encode(dataset)))
                bar = dict(close=i) if i==1 else dict(close=i,volume=2)
                source = dict(id="history",name="日線",status="已取得" if i==1 else "需核對")
                doc = dict(asset=dict(market="TW",symbol="2330"),date="2025-04-01",manifest=dict(dataset=key),
                           quality=dict(sources=[source]),research=dict(data=dict(prices=[bar])))
                doc["fetchStats"] = {"example.org": dict(attempts=i, received=1, lastReceived=stamp)}
                transfer.write_atomic(folder/"report.json",doc)
                (folder/"dashboard.html").touch()
        status, result = self.post(self.path,dict(op="inventory"))
        self.assertEqual(status,200,result)
        view = json.loads(result)
        group, = view["groups"]
        self.assertEqual((group["success"],group["total"]),(1,2))
        self.assertEqual(group["history"][0]["change"]["added"],["volume"])
        self.assertEqual(view["versions"][0]["changes"],[dict(name="prices",before="1",after="2")])
        self.assertEqual(view["duplicates"][0]["hash"],raw)
        self.assertEqual(len(view["duplicates"][0]["reports"]), 2)
        host, = view["hosts"]
        self.assertEqual((host["attempts"],host["received"],host["lastReceived"]), (3,2,stamp))
        self.assertEqual(host["history"][0]["stamp"], stamp)
        self.assertEqual(json.loads(self.post(self.path,dict(op="raw",version=version))[1])["text"],'{"a":1}')
        self.assertEqual(self.post(self.path,dict(op="raw",version=raw))[0],400)
        backup = recovery.snapshot(catalog.path(self.root))
        self.assertEqual(maintenance.verify_backups(self.root)["backups"][0]["status"],"通過")
        backup.write_bytes(b"damaged")
        self.assertIn("失敗",maintenance.verify_backups(self.root)["backups"][0]["status"])
