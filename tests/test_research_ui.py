import http.client
import io
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from quantpilot.research import providers, ui, ui_bundle


class UITests(unittest.TestCase):
    def test_data_health_lesson(self):
        base = "/tutorials/EP03/"
        status, data = self.request("GET", base + "EP03.json")
        self.assertEqual(status, 200)
        lesson = json.loads(data)
        self.assertEqual(lesson["title"], "資料管理與缺口檢查")
        self.assertEqual(lesson["durationSeconds"], 240)
        self.assertEqual([c["startSeconds"] for c in lesson["chapters"]], [0, 25, 75, 120, 190])
        self.assertTrue(self.request("GET", base + lesson["captions"])[1].startswith("WEBVTT"))
        self.assertEqual(self.request("GET", base + lesson["video"], headers={"Range":"bytes=4-7"}),
                         (206, "ftyp"))
        html = self.request("GET", "/")[1]
        for name in ("data-tutorial", "guide-data-tutorial"):
            self.assertEqual(html.count(f'id="{name}"'), 1)

    def test_first_research_lesson(self):
        base = "/tutorials/EP02/"
        status, data = self.request("GET", base + "EP02.json")
        self.assertEqual(status, 200)
        lesson = json.loads(data)
        self.assertEqual(lesson["durationSeconds"], 240)
        self.assertEqual([c["startSeconds"] for c in lesson["chapters"]], [0, 20, 80, 150, 190])
        self.assertTrue(self.request("GET", base + lesson["captions"])[1].startswith("WEBVTT"))
        self.assertEqual(self.request("GET", base + "EP01.json")[0], 404)
        self.assertEqual(self.request("GET", base + "../EP01/EP01.json")[0], 404)
        self.assertEqual(self.request("GET", "/tutorials/EP04/EP04.json")[0], 404)
        self.assertEqual(self.request("GET", base + lesson["video"], headers={"Range":"bytes=4-7"}),
                         (206, "ftyp"))
        html = self.request("GET", "/")[1]
        for name in ("overview-tutorial", "guide-research-tutorial"):
            self.assertEqual(html.count(f'id="{name}"'), 1)

    def test_tutorial_entry_points_and_chapters(self):
        status, html = self.request("GET", "/")
        self.assertEqual(status, 200)
        for name in ("lab-tutorial", "guide-tutorial", "tutorial-player"):
            self.assertEqual(html.count(f'id="{name}"'), 1, name)
        self.assertNotIn('src="/tutorials/', html)
        status, data = self.request("GET", "/tutorials/EP01/EP01.json")
        self.assertEqual(status, 200)
        lesson = json.loads(data)
        self.assertEqual([c["startSeconds"] for c in lesson["chapters"]], [0, 12, 45, 65, 95, 120, 160])
        with patch.object(ui.tutorials, "ROOT", self.root):
            self.assertEqual(self.request("GET", "/tutorials/EP01/" + lesson["video"])[0], 404)
            self.assertEqual(self.request("GET", "/")[0], 200)

    def test_local_tutorial(self):
        def get(name, **headers):
            conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
            self.addCleanup(conn.close)
            conn.request("GET", "/tutorials/EP01/" + name, headers=headers)
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(int(response.headers["Content-Length"]), len(body))
            return response.status, response.headers, body

        video = "EP01-master.mp4"
        status, headers, body = get(video)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "video/mp4")
        self.assertEqual(headers["Accept-Ranges"], "bytes")
        self.assertEqual(body[4:8], b"ftyp")
        size = len(body)
        for spec, start, end in [("0-1", 0, 1), ("21-35", 21, 35), ("-32", size-32, size-1),
                                 (f"{size-4}-", size-4, size-1), (f"{size-4}-{size}", size-4, size-1)]:
            status, headers, part = get(video, Range="bytes=" + spec)
            self.assertEqual(status, 206)
            self.assertEqual(headers["Content-Range"], f"bytes {start}-{end}/{size}")
            self.assertEqual(part, body[start:end+1])
        for spec in ("-0", "8-2", f"{size}-", "bad", "0-1,4-6"):
            status, headers, part = get(video, Range="bytes=" + spec)
            self.assertEqual((status, headers["Content-Range"], part), (416, f"bytes */{size}", b""))
        self.assertEqual(get("EP01.zh-TW.vtt")[2][:6], b"WEBVTT")
        self.assertEqual(get("EP01-cover.png")[1]["Content-Type"], "image/png")
        self.assertEqual(get("../../ui.py")[0], 404)
        self.assertEqual(get(video, Host="example.org")[0], 403)

    def test_startup_prints_plain_url(self):
        with patch.object(ui, "Server") as server, patch.object(ui.sys, "argv", ["ui", "--no-browser"]), \
                patch("builtins.print") as output:
            server.return_value.server_port = 8765
            server.return_value.serve_forever.side_effect = KeyboardInterrupt
            server.return_value.jobs.status.return_value = {"phase": "idle"}
            ui.main()
            output.assert_called_once_with("http://127.0.0.1:8765/", flush=True)
            server.return_value.server_close.assert_called_once()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.server = ui.Server(("127.0.0.1", 0), self.root)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, method, path, data=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        body = json.dumps(data) if data is not None else None
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        result = response.status, response.read().decode("utf-8")
        connection.close()
        return result

    def post(self, path, data):
        return self.request("POST", path, data, {"Content-Type": "application/json",
                            "X-Quantpilot-Token": self.server.token})

    def test_source_manager_requires_token_and_idle_transfer(self):
        path = "/api/sources"
        self.assertEqual(self.request("POST",path,dict(op="list"))[0],403)
        self.assertEqual(json.loads(self.post(path,dict(op="list"))[1])["sources"],[])
        with self.server.source_lock:
            self.assertEqual(self.post(path,dict(op="list"))[0],409)
            self.assertEqual(self.post("/api/transfer",dict(op="export",confirm=True))[0],409)

    def test_offline_import_requires_token(self):
        path = "/api/imports"
        self.assertEqual(self.request("POST",path,dict(op="schema"))[0],403)
        self.assertIn("news",json.loads(self.post(path,dict(op="schema"))[1]))
        self.assertEqual(self.post(path,dict(op="read",version="../"))[0],400)

    def test_data_tasks_require_token_and_reject_invalid_ids(self):
        path = "/api/data-tasks"
        self.assertEqual(self.request("POST", path, dict(op="list"))[0], 403)
        self.assertEqual(json.loads(self.post(path, dict(op="list"))[1]), {"jobs":[]})
        self.assertEqual(self.post(path, dict(op="status", id="../"))[0], 400)

    def test_data_health_requires_token_and_latest_snapshot(self):
        payload = dict(key="TW-2330", stamp="20261218T210000000000Z")
        self.assertEqual(self.request("POST", "/api/data-health", payload)[0], 403)
        self.assertEqual(self.post("/api/data-health", payload)[0], 400)
        self.assertEqual(self.post("/api/data-health", dict(payload, key="../TW-2330"))[0], 400)

    def test_events_require_token_and_valid_operation(self):
        payload = dict(key="TW-2330", op="view")
        self.assertEqual(self.request("POST", "/api/events", payload)[0], 403)
        self.assertEqual(self.post("/api/events", dict(payload, op="update"))[0], 400)
        self.assertEqual(self.post("/api/events", dict(payload, heat=999))[0], 400)

    def test_paper_post_requires_local_token_and_confirmation(self):
        payload = dict(op="view", key="TW-2330")
        self.assertEqual(self.request("POST", "/api/paper", payload)[0], 403)
        self.assertEqual(self.post("/api/paper", payload)[0], 200)
        for op in ("start", "order", "unknown"):
            self.assertEqual(self.post("/api/paper", dict(payload, op=op))[0], 400)

    def test_tracking_post_requires_local_token_and_known_operation(self):
        payload = dict(key="TW-2330", op="list")
        self.assertEqual(self.request("POST", "/api/tracking", payload)[0], 403)
        status, body = self.post("/api/tracking", payload)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["entries"], [])
        self.assertEqual(self.post("/api/tracking", dict(payload, op="update"))[0], 400)
        self.assertEqual(self.post("/api/tracking", dict(payload, op="review"))[0], 400)

    def test_history_api_requires_token_latest_and_review(self):
        folder, fixture = self.manual_fixture()
        payload = dict(key=fixture["key"], stamp=fixture["stamp"], date="2025-08-01")
        for route in ("/api/history/preview", "/api/history/apply"):
            self.assertEqual(self.request("POST", route, payload)[0], 403)
            self.assertEqual(self.post(route, dict(payload, key="../"))[0], 400)
        self.assertEqual(self.post("/api/history/apply", payload)[0], 400)
        with patch.object(ui.history, "inspect", return_value={"ready": False}) as preview:
            self.assertEqual(self.post("/api/history/preview", payload)[0], 200)
            preview.assert_called_once_with(self.root, payload)
        with patch.object(self.server.jobs, "_start") as start:
            self.assertEqual(self.post("/api/history/apply", dict(payload, approval="a"*64))[0], 200)
            start.assert_called_once_with([payload["key"]], False,
                                         ("repair", payload["stamp"], payload["date"], "a"*64))

    def test_lab_is_protected_and_does_not_block_report_reads(self):
        with patch.object(ui.lab, "worker", return_value={"python": "3"}) as worker:
            payload = {"task": "environment"}
            self.assertEqual(self.request("POST", "/api/lab", payload)[0], 403)
            self.assertEqual(self.post("/api/lab", {"engine": "invalid"})[0], 400)
            with self.server.lab_lock:
                self.assertEqual(self.post("/api/lab", payload)[0], 409)
                self.assertEqual(self.post("/api/restart", {})[0], 409)
                self.assertEqual(self.request("GET", "/api/reports")[0], 200)
            self.assertEqual(self.post("/api/lab", payload)[0], 200)
            worker.assert_called_once_with(self.root, payload)

    def test_period_api_validates_parameters_and_rejects_missing_files(self):
        folder, data = self.manual_fixture()
        url = "/api/series/" + data["key"] + "/" + data["stamp"]
        status, body = self.request("GET", url + "?months=60&basis=close")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["rows"], [])
        self.assertNotIn("本機論點", body)
        for query in ("?months=24", "?months=x", "?basis=other"):
            self.assertEqual(self.request("GET", url + query)[0], 400)
        self.assertEqual(self.request("GET", url.replace(data["key"], ".."))[0], 400)

    def test_assets_and_request_protection(self):
        status, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(self.server.token, page)
        self.assertEqual(self.request("GET", "/ui.js")[0], 200)
        self.assertEqual(self.request("GET", "/", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("POST", "/api/run", {"query": "2330"},
                         {"Content-Type": "application/json"})[0], 403)
        self.assertEqual(self.request("POST", "/api/run", {"query": "2330"},
                         {"Content-Type": "application/json", "X-Quantpilot-Token": self.server.token,
                          "Origin": "http://evil.example"})[0], 403)
        with patch.object(self.server.jobs, "start") as start:
            self.assertEqual(self.post("/api/run", {"query": "0050", "ai": False})[0], 200)
            start.assert_called_once_with("0050", False, None)
            self.assertEqual(self.post("/api/run", {"query": "AAPL", "scoreMonths": 36})[0], 200)
            start.assert_called_with("AAPL", False, 36)
        for value in (True, 1, "12", 18, 12.0):
            self.assertEqual(self.post("/api/batch", {"symbols": ["AAPL"], "scoreMonths": value})[0], 400)

    def test_matching_page_status_and_versioned_assets(self):
        info = json.loads(self.request("GET", "/api/version")[1])
        page = self.request("GET", "/")[1]
        self.assertEqual(info, json.loads(self.request("GET", "/api/status")[1])["service"])
        self.assertNotIn(self.server.token, str(info))
        for field in ("app", "build", "version", "instance", "commit"):
            self.assertIn(info[field], page)
        self.assertNotIn("__SRI_", page)
        self.assertNotIn("__VENDOR_", page)
        self.assertEqual(page.count("sha256-"), 41)
        for path in ("/chartworkspace.js", "/chartworkspace.css", "/linkstore.js", "/linked.js", "/linked.css", "/vendor/echarts/echarts.min.js",
                     "/vendor/lightweight-charts/lightweight-charts.standalone.production.js", "/reading.js", "/workflow.js", "/sources.js", "/imports.js", "/repair.js", "/tasks.js", "/transfer.js", "/datahealth.js", "/maintenance.js", "/chartbrief.js", "/desk.js", "/events.js", "/tracking.js", "/chartdata.js", "/chartcenter.js", "/decision.js", "/paper.js", "/validation.js", "/hybrid.js", "/backtest.js", "/completion.js", "/explore.js", "/overview.js", "/lab.js", "/charts.js", "/profiles.js",
                     "/reviewboard.js", "/analytics.js", "/scenario.js", "/quant.js", "/guide.js", "/curriculum.js", "/learning.js", "/classroom.js", "/academy.js", "/ui.js", "/ui.css"):
            self.assertEqual(self.request("GET", path + "?v=" + info["build"])[0], 200)
            self.assertEqual(self.request("GET", path + "?v=old")[0], 409)

    def test_history_is_embedded_in_the_local_page(self):
        from html.parser import HTMLParser

        class ReleaseParser(HTMLParser):
            entries = None

            def handle_starttag(self, tag, attrs):
                if tag == "section" and dict(attrs).get("id") == "release-panel":
                    self.entries = json.loads(dict(attrs)["data-releases"])

        status, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        parser = ReleaseParser()
        parser.feed(page)
        self.assertEqual(parser.entries, json.loads(json.dumps(ui_bundle.RELEASES)))
        self.assertEqual(parser.entries[0]["version"], json.loads(self.request("GET", "/api/version")[1])["version"])
        self.assertIn('id="guide-history"', page)
        self.assertNotIn("__QP_RELEASES__", page)

    def test_startup_identity_never_scans_disk(self):
        with patch.object(ui_bundle, "build_id", side_effect=AssertionError("unexpected scan")):
            status, raw = self.request("GET", "/api/version?mode=identity")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw), self.server.bundle.info)
        self.assertNotIn(self.server.token, raw)

    def test_same_version_different_build_and_unreadable_disk(self):
        info = self.server.bundle.info
        with patch.object(ui_bundle, "build_id", return_value="new-build"):
            result = json.loads(self.request("GET", "/api/version")[1])
            self.assertTrue(result["changed"])
            self.assertEqual(result["version"], info["version"])
            self.assertEqual(result["build"], info["build"])
            self.assertEqual(result["diskBuild"], "new-build")
        with patch.object(ui_bundle, "build_id", side_effect=OSError()):
            self.assertIsNone(json.loads(self.request("GET", "/api/version")[1])["diskBuild"])

    def test_portable_backup_requires_explicit_confirmation_and_idle_service(self):
        path = "/api/transfer"
        payload = dict(op="export",confirm=True)
        self.assertEqual(self.request("POST",path,payload)[0],403)
        self.assertEqual(self.post(path,dict(op="export"))[0],400)
        self.assertEqual(self.post(path,dict(payload,browser={"qp:theme":"dark"}))[0],400)
        self.assertEqual(self.post(path,dict(op="switch",id="../bad",confirm=True))[0],400)
        with patch.object(self.server.backtests,"running",return_value=True):
            self.assertEqual(self.post(path,payload)[0],409)
        status,body = self.post(path,dict(op="status"))
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)["active"],"original")

    def test_backup_read_only_status_confirmation_and_busy_guard(self):
        from quantpilot.quant import catalog
        path = "/api/catalog"
        payload = {"op":"backup", "confirm":True}
        self.assertEqual(self.request("POST", path, payload)[0], 403)
        self.assertEqual(self.post(path, {"op":"status"})[0], 200)
        self.assertFalse(catalog.path(self.root).exists())
        with catalog.execution(self.root, {}):
            pass
        self.assertEqual(self.post(path, {"op":"backup"})[0], 400)
        self.assertEqual(self.post(path, {"op":"restore", "confirm":True})[0], 400)
        with patch.object(self.server.backtests, "running", return_value=True):
            self.assertEqual(self.post(path, payload)[0], 409)
            self.assertEqual(self.post("/api/restart", {})[0], 409)
        status, body = self.post(path, payload)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["saved"], json.loads(body)["latest"])

    def test_changed_files_keep_original_bundle_until_restart(self):
        original = self.request("GET", "/desk.js")
        with patch.object(ui_bundle, "signature", return_value=[]):
            self.assertTrue(json.loads(self.request("GET", "/api/version")[1])["changed"])
            self.assertEqual(ui.existing_service(self.server.server_port), "outdated")
            self.assertEqual(original, self.request("GET", "/desk.js"))

    def test_duplicate_uses_existing_ui_without_opening_a_second_listener(self):
        port = self.server.server_port
        self.assertEqual(ui.existing_service(port), "current")
        with patch.object(ui, "PORT", port), patch.object(ui.sys, "argv", ["ui", "--no-browser"]), \
                patch("builtins.print") as output, patch.object(ui, "open_browser") as browser:
            self.assertEqual(ui.main(), 0)
            self.assertIn("已在執行", str(output.call_args_list))
            self.assertIn(f"http://127.0.0.1:{port}/", str(output.call_args_list))
            browser.assert_not_called()

    def test_legacy_and_unrelated_port(self):
        with patch.object(ui_bundle, "HTTPConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.side_effect = [b"", b'<meta name="quantpilot-token">QuantPilot', b"", b"other"]
            self.assertEqual(ui.existing_service(8765), "legacy")
            self.assertIsNone(ui.existing_service(8765))
        with patch.object(ui, "Server", side_effect=OSError()), patch.object(ui, "existing_service", return_value=None), \
                patch.object(ui.sys, "argv", ["ui"]), patch.object(ui.sys, "stderr", io.StringIO()), \
                patch.object(ui, "open_browser") as browser, self.assertRaises(SystemExit) as error:
            ui.main()
        self.assertEqual(error.exception.code, 1)
        browser.assert_not_called()

    def test_restart_requires_token_idle_and_blocks_followup_changes(self):
        path = "/api/restart"
        self.assertEqual(self.request("POST", path, {}, {"Content-Type":"application/json"})[0], 403)
        with patch.object(self.server.jobs, "status", return_value={"phase":"running"}):
            self.assertEqual(self.post(path, {})[0], 409)
        self.assertFalse(self.server.restart_requested)
        with patch.object(self.server, "shutdown") as shutdown:
            self.assertEqual(self.post(path, {})[0], 202)
            self.assertEqual(self.post(path, {})[0], 409)
            self.assertEqual(self.post("/api/run", {"query":"2330"})[0], 409)
            shutdown.assert_called_once()

    def test_restarts_use_same_directory_without_nested_supervisors(self):
        with patch.object(ui.subprocess, "call", side_effect=[ui.RESTART, 0]) as worker:
            self.assertEqual(ui.restart_workers(self.root), 0)
            self.assertEqual(worker.call_count, 2)
            for call in worker.call_args_list:
                self.assertEqual(call.args[0][-4:], ["--output", str(self.root), "--no-browser", "--worker"])

    def test_reports_and_approval(self):
        key, stamp = "US-TEST", "20261217T141342101086Z"
        folder = self.root / key / stamp
        folder.mkdir(parents=True)
        (folder / "dashboard.html").write_text("<h1>Report</h1>", encoding="utf-8")
        (folder / "report.json").write_text("{}", encoding="utf-8")
        (folder.parent / "state.json").write_text(json.dumps({"pending": {
            "id": "abc", "thesis": "Thesis", "status": "待使用者確認"}}), encoding="utf-8")
        entries = json.loads(self.request("GET", "/api/reports")[1])
        self.assertEqual(entries[0]["key"], key)
        self.assertEqual(self.request("GET", entries[0]["url"])[0], 200)
        self.assertEqual(self.request("GET", "/report/US-TEST/../state.json")[0], 404)
        self.assertEqual(self.request("GET", "/report/US-TEST/..")[0], 400)
        self.assertEqual(self.post("/api/approve", {"key": key, "id": "wrong"})[0], 400)
        self.assertEqual(self.post("/api/approve", {"key": key, "id": "abc"})[0], 400)
        state = json.loads((folder.parent / "state.json").read_text(encoding="utf-8"))
        self.assertNotIn("formal_thesis", state)
        self.assertEqual(state["pending"]["thesis"], "Thesis")

    def manual_fixture(self, fund=False):
        key = "TW-0050" if fund else "TW-2330"
        stamp = "20261217T141342101086Z"
        folder = self.root / key / stamp
        folder.mkdir(parents=True)
        sections = [{"blocks": [{"type": "text", "kind": "說明", "text": f"第{i}節"}]} for i in range(1, 19)]
        sections[3]["blocks"] = [{"type": "table", "headers": ["新聞"],
                                  "rows": [[f"標題{i}"] for i in range(10)]}]
        report = {"asset": {"name": "測試", "type": "ETF" if fund else "股票",
                            "market": "TW", "symbol": key[3:], "currency": "TWD"},
                  "date": "2026-12-17", "sections": sections, "errors": ["私人診斷"],
                  "research": {"formal_thesis": "本機論點", "pending": {"id": "private"}}}
        (folder / "report.json").write_text(json.dumps(report), encoding="utf-8")
        (folder / "dashboard.html").write_text("<main>原報告</main>", encoding="utf-8")
        (folder.parent / "state.json").write_text('{"open_l3":["event"]}', encoding="utf-8")
        return folder, {"key": key, "stamp": stamp}

    def test_industry_editor_only_updates_local_input(self):
        folder, data = self.manual_fixture()
        original = (folder / "report.json").read_bytes()
        route = "/api/industry"
        self.assertEqual(self.request("POST", route, data)[0], 403)
        self.assertEqual(self.post(route, {"key": "../test"})[0], 400)
        status, body = self.post(route, data)
        self.assertEqual(status, 200)
        draft = json.loads(body)
        edited = dict(data, version=draft["version"],
                      content=json.dumps({"key": data["key"], "sector": "測試"}))
        self.assertEqual(self.post(route, edited)[0], 200)
        self.assertEqual(self.post(route, edited)[0], 400)
        self.assertEqual((folder / "report.json").read_bytes(), original)
        saved = json.loads((folder.parent / "industry.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["sector"], "測試")

    def test_manual_preview_filters_and_etf(self):
        _, data = self.manual_fixture(fund=True)
        status, body = self.post("/api/manual/preview", data)
        self.assertEqual(status, 200)
        prompt = json.loads(body)["prompt"]
        for text in ("TW-0050", "追蹤誤差", "第6節", "標題7", "2026-12-17"):
            self.assertIn(text, prompt)
        for text in ("標題8", "第16節", "第18節", "私人診斷", "本機論點", "private"):
            self.assertNotIn(text, prompt)
        data.update(groups=["market"], topics=[], question="流動性有何變化？")
        prompt = json.loads(self.post("/api/manual/preview", data)[1])["prompt"]
        self.assertIn("流動性有何變化", prompt)
        self.assertNotIn("第6節", prompt)
        self.assertNotIn("追蹤誤差", prompt)

    def test_manual_round_trip_is_unverified_and_preserves_snapshot(self):
        folder, data = self.manual_fixture()
        originals = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        preview = json.loads(self.post("/api/manual/preview", data)[1])
        self.assertIn("EPS", preview["prompt"])
        data.update(digest=preview["digest"], source="模型", answer="<script>alert(1)</script>" + "證" * 9000)
        self.assertEqual(self.post("/api/manual/save", data)[0], 200)
        data["answer"] = "第二份回覆"
        self.assertEqual(self.post("/api/manual/save", data)[0], 200)
        history = json.loads(self.post("/api/manual/preview", data)[1])["history"]
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["answer"], "第二份回覆")
        self.assertEqual(history[0]["prompt"], preview["prompt"])
        for path in folder.glob("manual-*.json"):
            self.assertFalse(json.loads(path.read_text(encoding="utf-8"))["verified"])
        (folder / "manual-damaged.json").write_text("{", encoding="utf-8")
        item = json.loads(self.request("GET", "/api/reports")[1])[0]
        self.assertTrue(item["has_manual"])
        page = self.request("GET", item["url"])[1]
        self.assertIn("未查證", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script>", page)
        for path, before in originals.items():
            self.assertEqual(path.read_bytes(), before)

    def test_structured_and_markdown_attachments(self):
        folder, data = self.manual_fixture()
        data.update(mode="value", output="json")
        result = json.loads(self.post("/api/manual/preview", data)[1])
        self.assertIn("DCF", result["prompt"])
        data.update(digest=result["digest"], format="json", answer="bad json")
        self.assertEqual(self.post("/api/manual/save", data)[0], 400)
        self.assertFalse(list(folder.glob("manual-*.json")))
        parsed = {"標的": "TW-2330", "摘要": "獲利變化", "風險": ["需求變化"]}
        data["answer"] = json.dumps(parsed)
        self.assertEqual(self.post("/api/manual/save", data)[0], 200)
        record = json.loads(next(folder.glob("manual-*.json")).read_text(encoding="utf-8"))
        self.assertEqual(record["structured"], parsed)
        self.assertFalse(record["verified"])
        data.update(format="markdown", answer="# 摘要\n**風險** <script>alert(1)</script>")
        self.assertEqual(self.post("/api/manual/save", data)[0], 200)
        page = self.request("GET", f"/report/{data['key']}/{data['stamp']}")[1]
        self.assertIn("<strong>風險</strong>", page)
        self.assertIn("獲利變化", page)
        self.assertNotIn("<script>", page)

    def test_manual_rejects_invalid_or_stale_submissions(self):
        folder, data = self.manual_fixture()
        digest = json.loads(self.post("/api/manual/preview", data)[1])["digest"]
        data.update(digest=digest, answer="測試")
        self.assertEqual(self.request("POST", "/api/manual/save", data)[0], 403)
        for change in ({"stamp": "../"}, {"stamp": None}, {"groups": ["private"]}, {"groups": []},
                       {"topics": []}, {"answer": " "}, {"answer": "x"*50001},
                       {"question": "已變更"}, {"digest": "bad"}, {"key": "TW-9999"}):
            with self.subTest(change=list(change)):
                self.assertEqual(self.post("/api/manual/save", dict(data, **change))[0], 400)
        self.assertFalse(list(folder.glob("manual-*.json")))

    def test_l3_cannot_be_approved_early(self):
        folder = self.root / "TW-2330"
        folder.mkdir()
        (folder / "state.json").write_text(json.dumps({"pending": {"id": "abc", "thesis": "x",
            "review_required": True, "review_complete": False}}), encoding="utf-8")
        self.assertEqual(self.post("/api/approve", {"key": "TW-2330", "id": "abc"})[0], 400)

    def test_job_runs_without_ai_by_default(self):
        class Process:
            stdout = io.StringIO("資料完成\n")
            def wait(self):
                return 0
        with patch.object(ui.subprocess, "Popen", return_value=Process()) as popen:
            self.server.jobs.start("0050", False)
            for _ in range(100):
                if self.server.jobs.status()["phase"] != "running":
                    break
                time.sleep(.01)
            self.assertEqual(self.server.jobs.status()["phase"], "done")
            self.assertIn("--no-ai", popen.call_args.args[0])
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                self.server.jobs.start("2330", True)

    def test_provider_progress_on_failure(self):
        messages = []
        client = providers.Client(progress=messages.append)
        client.attempt("來源", lambda: int("invalid"))
        self.assertEqual(len(messages), 2)
        self.assertEqual(len(client.errors), 1)

    def test_browser_failure_is_reported(self):
        with patch.object(ui.webbrowser, "open", return_value=False), patch("builtins.print") as output:
            ui.open_browser("http://127.0.0.1:8765/")
            self.assertIn("http://127.0.0.1:8765/", output.call_args.args[0])
        with patch.object(ui.webbrowser, "open", side_effect=OSError), patch("builtins.print") as output:
            ui.open_browser("http://127.0.0.1:8765/")
            output.assert_called_once()

    def test_watchlist_persistence_and_validation(self):
        path = "/api/watchlist"
        for value in ("0050", "0050.TW", "nvda"):
            status, body = self.post(path, {"symbol": value, "action": "add"})
            self.assertEqual(status, 200)
        self.assertEqual(json.loads(self.request("GET", path)[1]), ["0050", "NVDA"])
        self.assertEqual(self.post(path, {"symbol": "../", "action": "add"})[0], 400)
        self.assertEqual(self.request("POST", path, {"symbol": "0050", "action": "remove"})[0], 403)
        self.assertEqual(json.loads(self.post(path, {"symbol": "0050", "action": "remove"})[1]), ["NVDA"])

    def test_snapshot_history_and_path(self):
        folder, item = self.manual_fixture()
        path = folder / "report.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        report.update(snapshot={"price": 99}, sentiment={"windows":{"30":{"index":100,"count":1}}})
        path.write_text(json.dumps(report), encoding="utf-8")
        status, body = self.request("GET", "/api/snapshot/" + item["key"] + "/" + item["stamp"])
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["price"], 99)
        self.assertIsNone(json.loads(body)["mood"])
        self.assertEqual(self.request("GET", "/api/snapshot/TW-2330/..")[0], 400)
        before = path.read_bytes()
        status, body = self.request("GET", "/api/analytics/" + item["key"] + "/" + item["stamp"])
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["history"], [])
        self.assertNotIn("本機論點", str(json.loads(body)))
        self.assertNotIn("private", body)
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(self.request("GET", "/api/analytics/TW-2330/..")[0], 400)
        for api in ("quant", "portfolio"):
            self.assertEqual(self.request("GET", "/api/"+api+"/TW-2330/..")[0], 400)
        suffix = item["key"]+"/"+item["stamp"]
        status, body = self.request("GET", "/api/quant/"+suffix)
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["blocks"])
        self.assertNotIn("本機論點", body)
        for query in ("?peer=../other", "?weight=nan", "?peer=US-ABC", "?weight=0", "?bad=1"):
            self.assertEqual(self.request("GET", "/api/portfolio/"+suffix+query)[0], 400)
        self.assertEqual(path.read_bytes(), before)
        rows = json.loads(self.request("GET", "/api/reports")[1])
        self.assertEqual(rows[0]["latest"]["price"], 99)
        self.assertEqual(self.request("GET", "/desk.js")[0], 200)

    def test_retry_source_scoped_to_valid_snapshot_and_token(self):
        folder, item = self.manual_fixture()
        data = dict(item, source="reddit")
        path = "/api/retry-source"
        self.assertEqual(self.request("POST", path, data, {"Content-Type": "application/json"})[0], 403)
        self.assertEqual(self.post(path, data)[0], 400)
        snapshot = folder / "report.json"
        report = json.loads(snapshot.read_text(encoding="utf-8"))
        report["research"]["data"] = {"events": []}
        snapshot.write_text(json.dumps(report), encoding="utf-8")
        with patch.object(self.server.jobs, "_start") as start:
            for changes in ({"stamp": ".."}, {"source": "https://example.org"}, {"key": "TW-0050"},
                            {"source": "flow"}, {"source": None}):
                self.assertEqual(self.post(path, dict(data, **changes))[0], 400)
            start.assert_not_called()
            self.assertEqual(self.post(path, data)[0], 200)
            start.assert_called_once_with([item["key"]], False, ("reddit", item["stamp"]))

    def test_batch_continues_after_failure(self):
        jobs = self.server.jobs
        def process(args, **kwargs):
            proc = unittest.mock.Mock()
            proc.stdout = io.StringIO("部分來源無法取得\n")
            proc.wait.return_value = 1 if args[-1] == "NVDA" else 0
            return proc
        with patch.object(ui.subprocess, "Popen", side_effect=process) as popen:
            self.assertEqual(self.post("/api/batch", {"symbols":["nvda","0050","NVDA"]})[0], 200)
            for _ in range(100):
                if jobs.status()["phase"] != "running":
                    break
                time.sleep(.01)
            self.assertEqual(jobs.status()["phase"], "partial")
            self.assertEqual([c.args[0][-1] for c in popen.call_args_list], ["NVDA","0050"])
            self.assertTrue(all("--no-ai" in c.args[0] for c in popen.call_args_list))
            self.assertTrue(jobs.status()["tasks"][1]["limited"])
        for invalid in ([], ["--help"], "AAPL", [None]):
            self.assertEqual(self.post("/api/batch", {"symbols":invalid})[0], 400)

    def test_batch_cancel_skips_queue(self):
        started, stopped = threading.Event(), threading.Event()
        class Process:
            stdout = io.StringIO()
            def wait(self, timeout=None):
                started.set()
                stopped.wait(2)
                return -1
            def terminate(self):
                stopped.set()
        jobs = self.server.jobs
        with patch.object(ui.subprocess, "Popen", return_value=Process()) as popen:
            jobs.batch(["0050", "NVDA"], False)
            self.assertTrue(started.wait(1))
            with self.assertRaises(ValueError):
                jobs.start("2330", False)
            jobs.cancel()
            for _ in range(100):
                if jobs.status()["phase"] != "running":
                    break
                time.sleep(.01)
            self.assertEqual(jobs.status()["phase"], "cancelled")
            self.assertEqual(popen.call_count, 1)
            self.assertEqual(jobs.status()["tasks"][1]["state"], "cancelled")


if __name__ == "__main__":
    unittest.main()
