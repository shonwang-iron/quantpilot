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

from quantpilot.research import providers, ui


class UITests(unittest.TestCase):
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
            start.assert_called_once_with("0050", False)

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
        self.assertEqual(self.post("/api/approve", {"key": key, "id": "abc"})[0], 200)
        state = json.loads((folder.parent / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["formal_thesis"], "Thesis")
        self.assertNotIn("pending", state)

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


if __name__ == "__main__":
    unittest.main()
