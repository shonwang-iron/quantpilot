"""Phase 2 acceptance fixtures. Local HTTP only, deterministic transport and storage."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from quantpilot.adapters import provider
from quantpilot.infra import migration, policy
from quantpilot.quant import catalog
from quantpilot.research import data_tasks, portable, providers, transfer
from tests import test_portable_transfer as archives, test_research_ui as web
from tests.test_data_tasks import ITEM
from tests.test_research_history import bar, document

KEY, STAMP = ITEM["key"], ITEM["stamp"]
QUERY = dict(symbols=[KEY], versions={KEY: STAMP}, interval="1d", rev=17, basis="raw",
             range=dict(**{"from": "2025-07-30"}, toExclusive="2025-08-06", exchangeZone="Asia/Taipei"))


class LocalQueries(unittest.TestCase):
    request = web.UITests.request
    post = web.UITests.post
    tearDown = web.UITests.tearDown

    def setUp(self):
        web.UITests.setUp(self)
        self.file = self.root / KEY / STAMP / "report.json"
        self.file.parent.mkdir(parents=True)
        self.file.with_name("dashboard.html").write_text("demo")
        transfer.write_atomic(self.file, document(factor=2))

    def ask(self, body, expected=200, route="/market/query"):
        path = "/api/v2" + route
        code, raw = (self.post(path, body) if body is not None else
                     self.request("GET", path, headers={"X-Quantpilot-Token": self.server.token}))
        self.assertEqual(code, expected, raw[:500])
        result = json.loads(raw)
        self.assertIn("requestId", result)
        return result

    def test_v1_v2_same_valid_rows_and_exclusive_end(self):
        for basis in ("raw", "adjusted"):
            url = "/api/series/"+KEY+"/"+STAMP+"?months=60&basis="+("close" if basis == "raw" else basis)
            status, raw = self.request("GET", url)
            self.assertEqual(status, 200)
            expected = [r for r in json.loads(raw)["rows"] if "2025-07-30" <= r[0] < "2025-08-06"]
            self.assertTrue(expected)
            req = dict(QUERY, basis=basis, limit=2)
            got, missing = [], []
            for _ in range(5):
                page = self.ask(req)
                self.assertEqual(page["rev"], 17)
                got.extend(x["row"] for x in page["data"]["bars"])
                missing.extend(page["data"]["missing"])
                req["cursor"] = page["meta"]["nextCursor"]
                if not req["cursor"]:
                    break
            self.assertIsNone(req["cursor"])
            self.assertEqual(got, expected)
            self.assertIn(["2025-08-01", KEY], missing)

    def test_linked_observations_are_opt_in_and_date_aligned(self):
        self.assertNotIn("linked", self.ask(QUERY)["data"]["bars"][0])
        self.ask(dict(QUERY, linked=True), 400)
        self.ask(dict(QUERY, basis="adjusted", linked=1), 400)
        doc = json.loads(self.file.read_text(encoding="utf8"))
        doc["sentiment"] = dict(timeline=[dict(date="2025-08-05", index=0, count=1)])
        transfer.write_atomic(self.file, doc)
        page = self.ask(dict(QUERY, linked=True, basis="adjusted"))
        bars = {b["row"][0]: b["linked"] for b in page["data"]["bars"]}
        self.assertEqual(bars["2025-08-05"]["mood"], 0)
        self.assertTrue(all(v["mood"] is None for k, v in bars.items() if k != "2025-08-05"))
        self.assertEqual(set(bars["2025-08-05"]), {"macd", "rsi", "mood", "benchmark"})

    def test_batch_pagination_and_stale_cursor(self):
        key = "TW-2454"
        second = self.root / key / STAMP
        second.mkdir(parents=True)
        second.joinpath("dashboard.html").write_text("ok")
        doc = document()
        doc["asset"] = dict(doc["asset"], symbol="2454")
        transfer.write_atomic(second/"report.json", doc)
        body = dict(QUERY, symbols=[KEY, key], versions={KEY:STAMP, key:STAMP}, limit=2)
        response = self.ask(body)
        self.assertEqual([b["symbol"] for b in response["data"]["bars"]], [KEY, key])
        cursor = response["meta"]["nextCursor"]
        for changed in (dict(body, basis="adjusted"), dict(body, limit=1)):
            self.assertEqual(self.ask(dict(changed, cursor=cursor), 409)["error"]["code"], "SNAPSHOT_CHANGED")
        transfer.write_atomic(self.file, document())
        self.assertEqual(self.ask(dict(body, cursor=cursor), 409)["error"]["code"], "SNAPSHOT_CHANGED")

    def test_rejections_and_rollback(self):
        for req, code, reason in (
            (dict(QUERY, range={"from":"2025-01-01","toExclusive":"2025-01-01"}),400,"INVALID_RANGE"),
            (dict(QUERY, asOf="2020-01-01T00:00:00Z"),409,"SNAPSHOT_CHANGED"),
            (dict(QUERY, limit=2001),413,"TOO_LARGE"),
            (dict(QUERY, symbols=[KEY]*21),413,"TOO_LARGE"),
            (dict(QUERY, interval="1m"),422,"UNSUPPORTED_BASIS"),
            (dict(QUERY, versions={KEY:"20260612T000000000000Z"}),404,"NOT_FOUND"),
            (dict(QUERY, token="fake-private"),400,"INVALID_REQUEST")):
            result = self.ask(req, code)
            self.assertEqual(result["error"]["code"], reason)
            self.assertNotIn("fake-private", str(result))
        api = self.server.api_v2
        with patch.object(api, "inflight", 4):
            self.ask(QUERY, 429)
        with patch.object(api, "enabled", False):
            self.ask(QUERY, 404)
            self.assertEqual(self.request("GET", "/api/reports")[0], 200)

    def test_unauthorized_or_stale_never_opens_transport(self):
        with patch.object(policy, "open_request") as transport, patch("urllib.request.build_opener") as external:
            self.assertEqual(self.request("GET", "/api/v2/health")[0], 403)
            for headers in ({}, {"Origin":"https://example.org", "X-Quantpilot-Token":self.server.token},
                            {"Host":"remote.invalid", "X-Quantpilot-Token":self.server.token}):
                self.assertEqual(self.request("POST","/api/v2/market/query",QUERY,headers)[0],403)
            self.server.restart_requested = True
            self.ask(QUERY,409)
            self.assertEqual(self.post("/api/updates",dict(op="online", confirm=True))[0],409)
            transport.assert_not_called()
            external.assert_not_called()

    def test_cancel_resume_without_publishing_a_partial_result(self):
        entered, proceed = threading.Event(), threading.Event()
        center = self.server.data_tasks
        original = center.step

        def barrier(job, index, stage, **info):
            if stage == "重驗":
                entered.set()
                proceed.wait(10)
            return original(job, index, stage, **info)

        request = dict(items=[ITEM], idempotencyKey="unique")
        with patch.object(center, "step", barrier):
            ident = self.ask(request, 202, "/jobs")["jobId"]
            url = "/jobs/"+ident
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.ask(request, 202, "/jobs")["jobId"], ident)
                self.ask(dict(request, items=[ITEM, ITEM]),409,"/jobs")
                self.assertTrue(self.ask(None, 200, url)["cancellable"])
                self.assertTrue(self.ask(QUERY)["data"]["bars"])
                for _ in range(2):
                    self.ask(dict(idempotencyKey="stop"),202,url+"/cancel")
            finally:
                proceed.set()
            center.worker.join(6)
        self.assertEqual(self.ask(None, 200, url)["status"], "cancelled")
        self.assertFalse((center.folder(ident)/"0.json").exists())
        # Reopen from disk as a restarted service would.
        from quantpilot.api.v2 import LocalAPI
        self.server.data_tasks = data_tasks.TaskCenter(self.root)
        self.server.api_v2 = LocalAPI(self.server)
        self.ask(dict(idempotencyKey="again"),202,url+"/resume")
        self.server.data_tasks.worker.join(8)
        self.assertEqual(self.ask(None,200,url)["data"]["counts"]["success"],1)
        self.assertEqual(self.ask(dict(idempotencyKey="stop"),202,url+"/cancel")["status"],"completed")


class SourcePolicy(unittest.TestCase):
    def test_destinations_and_allowlisted_logs(self):
        url = "https://query1.finance.yahoo.com/test"
        with patch.object(policy, "open_request") as transport:
            for permission in (policy.Approval(False), policy.Approval(True, current=False)):
                with self.assertRaises(ValueError):
                    providers.Client(approval=permission).get(url)
            client = providers.Client(approval=policy.Approval(True))
            for target, kw in ((url,dict(finmind=True)), ("https://127.0.0.1/",{}),
                               ("https://query1.finance.yahoo.com.invalid/",{}),
                               ("https://finnhub.io/api/v1/stock/x", dict(finnhub=True))):
                with self.assertRaises(ValueError):
                    client.get(target, **kw)
            transport.assert_not_called()
        self.assertEqual(policy.diagnostic("market", status=429, url=url, key="secret", body="private"),
                         dict(operation="market", status=429))
        self.assertIsNone(policy.progress("Authorization: Bearer private"))
        self.assertNotIn("secret", policy.progress("研究報告已儲存 C:/secret"))

    def test_offline_blocks_update_before_transport(self):
        from quantpilot.research import updates
        with patch.dict("os.environ", QUANTPILOT_OFFLINE="1"), patch("urllib.request.build_opener") as opener:
            with self.assertRaises(ValueError):
                updates.online()
            opener.assert_not_called()

    def test_http_retry_after_and_private_stats(self):
        url = "https://www.twse.com.tw/api?query=private"
        failure = HTTPError(url, 429, "private", {"Retry-After":"60"}, None)
        with patch.object(policy, "open_request", side_effect=failure) as request:
            client = providers.Client(approval=policy.Approval(True))
            for _ in range(2):
                with self.assertRaises(policy.RateLimited):
                    client.get(url)
            self.assertEqual(request.call_count, 1)
            self.assertNotIn("private", str(client.fetch_stats))

    def test_checkpoint_revisions_and_reopen_after_throttle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            def opened():
                return provider.Windows(root, root, KEY, "health", policy.Approval(True), clock=lambda: now)
            now = 100
            a, b, c = (bar("2025-07-0"+str(i)) for i in (1,3,5))
            first = [bar("2025-07-02"), dict(obtained="2025-07-02T14:00:00Z")]
            last = [bar("2025-07-04"), dict(obtained="2025-07-04T14:00:00Z")]
            def valid(row, ref):
                return row, ref
            window = opened()
            window.fetch(a,b,lambda:[first,first],valid)
            now += 1
            with self.assertRaises(policy.RateLimited):
                window.fetch(b,c,Mock(side_effect=policy.RateLimited(60)),valid)
            again = opened()
            self.assertIsNone(again.state["watermark"])
            never = Mock(side_effect=AssertionError("duplicate download"))
            self.assertEqual(again.fetch(a,b,never,valid),[tuple(first)])
            with self.assertRaises(policy.RateLimited):
                again.fetch(b,c,never,valid)
            now += 61
            again.fetch(b,c,lambda:[last],valid)
            self.assertEqual(again.prepare(["2025-07-02","2025-07-04"])["versions"],2)
            again.save()
            again.partial.unlink()
            for amount, expected in ((100,2),(105,3)):
                now += 1
                update = opened()
                changed = [dict(first[0],close=amount),first[1]]
                update.fetch(a,b,lambda:[changed],valid)
                self.assertEqual(update.prepare(["2025-07-02"])["versions"],expected)
                self.assertTrue(update.describe("2025-07-07")["stale"])
                update.save()
                update.partial.unlink()
            self.assertEqual(len(opened().state["versions"]),3)


class Restore(unittest.TestCase):
    setUp = archives.TransferTests.setUp
    export = archives.TransferTests.export
    trial = archives.TransferTests.trial

    def test_v1_and_v2_trial_roundtrip(self):
        stream = self.export()
        self.assertEqual(self.manager.receive(stream)["format"], migration.FORMAT)
        def to_legacy(doc, files):
            doc.pop("contracts")
            doc.update(format=migration.LEGACY, app="1.49.0")
        legacy = archives.changed(stream, to_legacy)
        legacy_bytes = legacy.getvalue()
        original = (self.folder.parent/"state.json").read_bytes()
        trial = self.trial(legacy)
        self.manager.activate(dict(current="original",id=trial["id"],confirm=True))
        self.assertEqual((self.manager.root/KEY/"state.json").read_bytes(), original)
        self.manager.activate(dict(current=trial["id"],id="original",confirm=True))
        self.assertEqual((self.folder.parent/"state.json").read_bytes(), original)
        self.assertEqual(legacy.getvalue(), legacy_bytes)

    def test_old_schema_upgrade_in_trial_only(self):
        def older(doc, files):
            doc.pop("contracts")
            doc.update(format=migration.LEGACY, app="1.49.0", schema=4)
            db = Path(self.home.parent) / "old.sqlite3"
            db.write_bytes(files[portable.DB])
            with closing(sqlite3.connect(db)) as con:
                con.execute("DROP TABLE catalog_migrations")
                con.execute("DROP TABLE forward_log")
                con.execute("PRAGMA user_version=4")
                con.commit()
            files[portable.DB] = db.read_bytes()
            doc["counts"].pop("forward_log")
            record = next(f for f in doc["files"] if f["path"] == portable.DB)
            record.update(size=len(files[portable.DB]),sha256=hashlib.sha256(files[portable.DB]).hexdigest())
        old = archives.changed(self.export(), older)
        trial = self.trial(old)
        self.manager.activate(dict(current="original",id=trial["id"],confirm=True))
        for db, version in ((self.home.parent/"old.sqlite3",4), (catalog.path(self.manager.root),5)):
            with closing(sqlite3.connect(db)) as con:
                self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], version)

    def test_bad_contract_and_damaged_trial_never_switch(self):
        bad = archives.changed(self.export(), lambda doc, files:doc["contracts"].update(api=999))
        with self.assertRaises(ValueError):
            self.manager.receive(bad)
        trial = self.trial(self.export())
        db = catalog.path(trial["root"])
        db.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            self.manager.activate(dict(current="original",id=trial["id"],confirm=True))
        self.assertEqual(self.manager.active,"original")
