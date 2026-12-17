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
